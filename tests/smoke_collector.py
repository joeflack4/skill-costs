"""Runs the collector as a person would, against a tiny stand-in dashboard, on whatever system this is. Needs no packages."""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "collector" / "skill_costs.py"
TOKEN = "sc_c0123456789_" + "a" * 43
got = []


class Dashboard(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        good = self.headers["Authorization"] == f"Bearer {TOKEN}"
        got.append((self.path, good, body))
        self.send_response(200 if good else 401)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Dashboard)
threading.Thread(target=server.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    project = home / ".claude" / "projects" / "-made-up"
    project.mkdir(parents=True)
    reply = {"type": "assistant", "timestamp": "2030-01-05T10:00:00Z", "attributionSkill": "tidy", "message": {
        "id": "m1", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "private é"}], "usage": {"input_tokens": 1, "output_tokens": 2}}}
    (project / "s1.jsonl").write_text(json.dumps(reply, ensure_ascii=False) + "\n", encoding="utf-8")
    env = {**os.environ, "SKILL_COSTS_HOME": str(home / "data"), "SKILL_COSTS_NAME": "skill-costs-smoke-test", "CLAUDE_CONFIG_DIR": str(home / ".claude")}

    def command(*args, **more):
        done = subprocess.run([sys.executable, str(SCRIPT), *args], env=env, capture_output=True, text=True, **more)
        assert done.returncode == 0, (args, done.stdout, done.stderr)
        return done.stdout

    assert "private" not in command("run", "--dry-run")
    command("setup", "--url", f"http://127.0.0.1:{server.server_port}", "--token-stdin", input=TOKEN + "\n")
    assert "saved" in command("status")
    assert "sent 1 requests" in command("run")
    assert "sent 0 requests" in command("run")
    assert [(path, good) for path, good, _ in got] == [("/api/heartbeat", True), ("/api/ingest", True)]
    assert got[1][2]["requests"][0]["skill"] == "tidy" and "private" not in json.dumps(got)
    if os.environ.get("CI"):  # real background jobs only on throwaway machines
        if sys.platform.startswith("linux") and not shutil.which("crontab"):
            print("no cron here, so `install` was not tested")
        else:
            command("install")
    command("uninstall")
    assert "missing" in command("status")
print("ok on", sys.platform, sys.version.split()[0])
