#!/usr/bin/env python3
"""Reads Claude Code's local transcripts and sends token counts and skill names to a skill-costs dashboard.

Never sent: prompts, replies, commands, file names, folders, account details, or session titles you haven't approved.
Needs Python 3.9 or newer and nothing else. Run `python3 skill_costs.py --help`.
"""
import argparse, base64, ctypes, fnmatch, getpass, json, os, plistlib, re, shutil, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

HOME = Path.home()
DATA = Path(os.environ.get("SKILL_COSTS_HOME") or HOME / ".skill-costs")
CONFIG, STATE, LOG = DATA / "config.json", DATA / "state.json", DATA / "collector.log"
NAME = os.environ.get("SKILL_COSTS_NAME") or "skill-costs"  # tests use another name, so they can't touch a real setup
SERVICE, LABEL = f"{NAME}-ingest-token", f"com.{NAME}.collector"
EVERY = 10  # minutes
HEARTBEAT = 12 * 3600  # seconds; tells the dashboard that a quiet computer is still working
DEFAULT_TITLES = ["*-orchestrator*"]
ID = re.compile(r"[A-Za-z0-9_.:-]{1,120}")


# ---------- reading transcripts ----------

def transcripts(root):
    """Return {session id: [main file, sub-agent files...]}."""
    groups = {}
    for path in sorted(root.glob("*/*.jsonl")):
        if ID.fullmatch(path.stem):
            groups.setdefault(path.stem, []).append(path)
            groups[path.stem] += sorted((path.parent / path.stem / "subagents").rglob("*.jsonl"))
    return groups


def records(path):
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue  # a live session may still be writing its last line
            if isinstance(record, dict):
                yield record


def clean(name):
    name = re.sub(r"[\x00-\x1f]", " ", str(name)).strip()
    return name[:120] or None


def first_text(message):
    content = (message or {}).get("content")
    if isinstance(content, str):
        return content
    return next((b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == "text"), "")


def read_session(session_id, paths, approved):
    """Return (session, requests) with names and numbers only. One request per API reply, however many lines it fills."""
    title = task = total = None
    seen, order, started_by, parents = {}, [], {}, {}
    for path in paths:
        agent = None
        if path is not paths[0]:
            agent = path.stem[:120]
            try:
                parents[agent] = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8")).get("toolUseId")
            except (OSError, ValueError):
                parents[agent] = None
        instruction = loaded = waiting = None  # `loaded` is the skill a sub-agent loaded itself, used from its next reply on
        for record in records(path):
            kind, message = record.get("type"), record.get("message")
            if kind == "custom-title" and not agent:
                title = clean(record.get("customTitle") or "")
            elif kind == "cost-state" and not agent:
                total = record.get("totalCostUSD")
            elif kind == "user" and not agent and task is None and not order:
                match = re.match(r'\s*<scheduled-task name="([^"]+)"', first_text(message))
                task = clean(match[1]) if match else None
            elif kind == "user" and agent and record.get("promptId") not in (None, instruction):
                instruction = record["promptId"]
                loaded, waiting = None, None  # a new instruction ends the skill, as it does in a main conversation
            elif kind == "assistant" and isinstance(message, dict):
                model, usage, message_id = message.get("model"), message.get("usage"), message.get("id")
                if model == "<synthetic>" or not usage or not model or not ID.fullmatch(str(message_id)):
                    continue
                if message_id not in seen:
                    if waiting and waiting[0] != message_id:
                        loaded, waiting = waiting[1], None
                    seen[message_id] = dict(message_id=message_id, session_id=session_id, agent_id=agent,
                                            ts=record.get("timestamp"), model=clean(model), own=loaded)
                    order.append(message_id)
                row = seen[message_id]
                if row["agent_id"] != agent:
                    continue  # a forked sub-agent's copy of a reply that its parent already has
                cache = usage.get("cache_creation") or {}
                written, hour = usage.get("cache_creation_input_tokens") or 0, cache.get("ephemeral_1h_input_tokens") or 0
                # Repeated lines carry the same usage, so the last one replaces the others instead of adding to them.
                row.update(input_tokens=usage.get("input_tokens") or 0, cache_write_1h=hour,
                           cache_write_5m=cache.get("ephemeral_5m_input_tokens", max(written - hour, 0)) or 0,
                           cache_read=usage.get("cache_read_input_tokens") or 0, output_tokens=usage.get("output_tokens") or 0,
                           web_searches=(usage.get("server_tool_use") or {}).get("web_search_requests") or 0,
                           speed=usage.get("speed") or "standard", us_only=usage.get("inference_geo") == "us")
                if record.get("attributionSkill"):
                    row["label"] = clean(record["attributionSkill"])
                for block in message.get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        started_by[block.get("id")] = message_id
                        if block.get("name") == "Skill" and agent:
                            waiting = (message_id, clean((block.get("input") or {}).get("skill") or ""))

    def label(message_id, depth=0):
        row = seen.get(message_id)
        if not row or depth > 10:
            return None, "none"
        if row.get("label"):
            return row["label"], "claude_code"
        if row["own"]:
            return row["own"], "subagent_call"
        if row["agent_id"]:
            name, _ = label(started_by.get(parents.get(row["agent_id"])), depth + 1)
            return name, "parent" if name else "none"
        return None, "none"

    requests = []
    for message_id in order:
        row = dict(seen[message_id])
        row["skill"], row["label_source"] = label(message_id)
        row.pop("own"), row.pop("label", None)
        requests.append(row)
    requests = [r for r in requests if r["ts"]]
    if not requests:
        return None, []
    if not task and not (title and any(fnmatch.fnmatch(title.lower(), p.lower()) for p in approved)):
        title = None
    session = dict(session_id=session_id, title=task or title, scheduled_task=task,
                   started_at=min(r["ts"] for r in requests), claude_total=total)
    return session, requests


# ---------- settings and the token ----------

def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path, value):
    DATA.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=1), encoding="utf-8")
    if os.name == "posix":
        temporary.chmod(0o600)
    temporary.replace(path)


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def windows_protect(data, undo=False):
    """Windows data protection: only this Windows user can read the result back."""
    source, result = Blob(len(data), ctypes.create_string_buffer(data, len(data))), Blob()
    crypt = ctypes.windll.crypt32
    call = crypt.CryptUnprotectData if undo else crypt.CryptProtectData
    if not call(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise OSError("Windows could not protect or read the token")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(result.data, ctypes.c_void_p))


def save_token(token):
    if not re.fullmatch(r"sc_[A-Za-z0-9-]+_[A-Za-z0-9_-]{43}", token):
        sys.exit("That doesn't look like a computer token. Copy it again from Settings > Computers.")
    if sys.platform == "darwin":
        # `security -i` takes the command on standard input, so the token never shows in the process list.
        command = f'add-generic-password -U -s "{SERVICE}" -a "{getpass.getuser()}" -w "{token}"\n'
        done = subprocess.run(["security", "-i"], input=command, text=True, capture_output=True)
        if done.returncode or read_token() != token:
            sys.exit("Could not save the token in Keychain.")
    elif os.name == "nt":
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "token.bin").write_bytes(windows_protect(token.encode()))
    else:
        DATA.mkdir(parents=True, exist_ok=True)
        with open(os.open(DATA / "token", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
            out.write(token)


def read_token():
    if sys.platform == "darwin":
        done = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", getpass.getuser(), "-w"], capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None
    try:
        if os.name == "nt":
            return windows_protect((DATA / "token.bin").read_bytes(), undo=True).decode()
        return (DATA / "token").read_text().strip()
    except OSError:
        return None


# ---------- sending ----------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # never carry the token to another address


def post(url, token, path, body):
    request = urllib.request.Request(url + path, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {token}", "User-Agent": "skill-costs-collector"})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=90) as response:
        return json.loads(response.read())


def projects_folder(config):
    return Path(config.get("projects") or Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "projects")


def fingerprint(paths):
    stats = [p.stat() for p in paths]
    return [len(paths), sum(s.st_size for s in stats), max(int(s.st_mtime) for s in stats)]


def run(config, dry_run=False, everything=False):
    root, approved = projects_folder(config), config.get("titles", DEFAULT_TITLES)
    if not root.is_dir():
        sys.exit("No Claude Code transcripts found on this computer.")
    state = load(STATE, {})
    target = [config.get("url"), approved]  # a new address or title list means everything must be sent again
    known = {} if everything or state.get("target") != target else state.get("files", {})
    changed = []
    for session_id, paths in transcripts(root).items():
        try:
            mark = fingerprint(paths)
        except OSError:
            continue  # deleted while we were looking
        if known.get(session_id) != mark:
            session, requests = read_session(session_id, paths, approved)
            changed.append((session_id, mark, session, requests))
    # Oldest first, so a copied conversation stays with the session it came from.
    changed.sort(key=lambda c: c[2]["started_at"] if c[2] else "")
    if dry_run:
        print(json.dumps({"sessions": [c[2] for c in changed if c[2]], "requests": [r for c in changed for r in c[3]]}, indent=1))
        return
    token = read_token()
    if not config.get("url") or not token:
        sys.exit("Not set up yet. Run: skill_costs.py setup --url https://YOUR-DASHBOARD")
    sent = 0
    for session_id, mark, session, requests in changed:
        for start in range(0, len(requests), 1000):
            post(config["url"], token, "/api/ingest", {"sessions": [session], "requests": requests[start:start + 1000]})
        sent += len(requests)
        known[session_id] = mark
        save(STATE, {"target": target, "files": known, "last_sent": time.time()})
    if not sent and time.time() - state.get("last_sent", 0) > HEARTBEAT:
        post(config["url"], token, "/api/heartbeat", {})
        save(STATE, {"target": target, "files": known, "last_sent": time.time()})
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"sent {sent} requests from {sum(1 for c in changed if c[3])} changed sessions")


# ---------- commands ----------

def setup(args):
    address = urllib.parse.urlsplit(args.url)
    if not address.hostname or not (address.scheme == "https" or address.hostname in ("localhost", "127.0.0.1")):
        sys.exit("The dashboard address must start with https://")
    token = (sys.stdin.readline() if args.token_stdin else getpass.getpass("Paste this computer's token (it stays hidden): ")).strip()
    save_token(token)
    config = load(CONFIG, {})
    config["url"] = f"{address.scheme}://{address.netloc}"
    config["titles"] = args.titles if args.titles is not None else config.get("titles", DEFAULT_TITLES)
    save(CONFIG, config)
    post(config["url"], token, "/api/heartbeat", {})
    print("Connected. Next: `run --dry-run` shows exactly what would be sent, `run` sends it, `install` repeats it every 10 minutes.")


def installed_script():
    """The background job runs a copy, so moving or updating the repo can't break it or change it unnoticed."""
    DATA.mkdir(parents=True, exist_ok=True)
    copy = DATA / "skill_costs.py"
    if Path(__file__).resolve() != copy.resolve():
        shutil.copyfile(__file__, copy)
    return copy


def install(args):
    script = installed_script()
    if sys.platform == "darwin":
        plist = HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(plistlib.dumps({
            "Label": LABEL, "ProgramArguments": [sys.executable, str(script), "run"], "StartInterval": EVERY * 60,
            "RunAtLoad": True, "ProcessType": "Background", "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG)}))
        domain = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
        for attempt in range(5):  # launchd can need a moment to finish removing the old job
            done = subprocess.run(["launchctl", "bootstrap", domain, str(plist)], capture_output=True, text=True)
            if done.returncode == 0:
                break
            time.sleep(1)
    elif os.name == "nt":
        python = Path(sys.executable).with_name("pythonw.exe")  # no console window flashing up
        command = f'"{python if python.exists() else sys.executable}" "{script}" run --log'
        done = subprocess.run(["schtasks", "/Create", "/F", "/TN", NAME, "/SC", "MINUTE", "/MO", str(EVERY), "/TR", command],
                              capture_output=True, text=True)
    else:
        line = f'*/{EVERY} * * * * "{sys.executable}" "{script}" run --log # {LABEL}'
        done = subprocess.run(["crontab", "-"], input="\n".join(other_cron_lines() + [line]) + "\n", capture_output=True, text=True)
    if done.returncode:
        sys.exit("Could not install the background job: " + done.stderr.strip())
    print(f"Installed. It runs every {EVERY} minutes. Log: {LOG}")


def other_cron_lines():
    done = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return [x for x in done.stdout.splitlines() if LABEL not in x] if done.returncode == 0 else []


def uninstall(args):
    if sys.platform == "darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        (HOME / "Library/LaunchAgents" / f"{LABEL}.plist").unlink(missing_ok=True)
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", getpass.getuser()], capture_output=True)
    elif os.name == "nt":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", NAME], capture_output=True)
    else:
        subprocess.run(["crontab", "-"], input="\n".join(other_cron_lines()) + "\n", text=True, capture_output=True)
    for name in ("config.json", "state.json", "collector.log", "token", "token.bin", "skill_costs.py"):
        (DATA / name).unlink(missing_ok=True)
    print("Removed the background job, token and settings from this computer. Data already sent stays on the dashboard.")


def status(args):
    config, state = load(CONFIG, {}), load(STATE, {})
    last = state.get("last_sent")
    print("Dashboard:", config.get("url", "not set up"))
    print("Token:", "saved" if read_token() else "missing")
    print("Approved session titles:", ", ".join(config.get("titles", DEFAULT_TITLES)) or "none")
    print("Last sent:", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last)) if last else "never")


def main():
    parser = argparse.ArgumentParser(description="Send Claude Code token counts and skill names to a skill-costs dashboard.")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("setup", help="connect this computer to a dashboard")
    p.add_argument("--url", required=True, help="the dashboard's address")
    p.add_argument("--titles", nargs="*", metavar="PATTERN", help="session titles that may be sent, such as '*-orchestrator*' (no value: none)")
    p.add_argument("--token-stdin", action="store_true", help="read the token from standard input instead of asking")
    p = commands.add_parser("run", help="send anything new")
    p.add_argument("--dry-run", action="store_true", help="print what would be sent and send nothing")
    p.add_argument("--all", action="store_true", help="look at every session again (safe: nothing is counted twice)")
    p.add_argument("--log", action="store_true", help="write messages to the log file")
    for name, text in (("install", "run every 10 minutes in the background"), ("uninstall", "remove the job, token and settings"),
                       ("status", "show what is set up")):
        commands.add_parser(name, help=text)
    args = parser.parse_args()
    if args.command != "run":
        return {"setup": setup, "install": install, "uninstall": uninstall, "status": status}[args.command](args)
    if LOG.exists() and LOG.stat().st_size > 1_000_000:
        LOG.write_text("")
    if args.log:
        DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8")
    run(load(CONFIG, {}), args.dry_run, args.all)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        hint = " The token was refused: make a new one in Settings > Computers." if error.code == 401 else ""
        sys.exit(f"{time.strftime('%Y-%m-%d %H:%M:%S')} The dashboard answered {error.code}.{hint}")
    except (urllib.error.URLError, OSError) as error:
        sys.exit(f"{time.strftime('%Y-%m-%d %H:%M:%S')} Could not finish: {getattr(error, 'reason', error)}")
