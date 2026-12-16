"""Made-up transcripts only. They copy the shape of Claude Code's files, not anybody's content."""
import json, subprocess, sys
import pytest
import skill_costs as collector

SECRET = "private words that must never leave this computer"


def reply(message_id, skill=None, tool=None, lines=1, output=10, minute=0, **usage):
    content = [{"type": "text", "text": SECRET}] + ([{"type": "tool_use", "id": tool[0], "name": tool[1], "input": tool[2]}] if tool else [])
    record = {"type": "assistant", "timestamp": f"2030-01-05T10:{minute:02}:00Z", "cwd": f"/{SECRET}", "gitBranch": SECRET,
              "message": {"id": message_id, "model": "claude-opus-5-5", "content": content, "usage": {
                  "input_tokens": 1, "cache_creation_input_tokens": 30, "cache_read_input_tokens": 40, "output_tokens": output,
                  "cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 20}, **usage}}}
    if skill:
        record["attributionSkill"] = skill
    return [record] * lines


def prompt(text=SECRET):
    return [{"type": "user", "message": {"role": "user", "content": text}}]


@pytest.fixture
def write(tmp_path):
    def write(session, records, agent=None, started_by=None, tail=""):
        folder = tmp_path / "projects" / "-made-up"
        path = folder / f"{session}.jsonl" if not agent else folder / session / "subagents" / f"agent-{agent}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records) + tail)
        if agent:
            path.with_suffix(".meta.json").write_text(json.dumps({"toolUseId": started_by, "description": SECRET}))
        return tmp_path / "projects"
    return write


def read(root, approved=()):
    return {k: collector.read_session(k, v, approved) for k, v in collector.transcripts(root).items()}


def labels(requests):
    return {r["message_id"]: (r["skill"], r["label_source"]) for r in requests}


def test_repeated_lines_count_once_and_partial_lines_are_skipped(write):
    root = write("s1", prompt() + reply("m1", lines=4) + reply("m2", "a:tidy"), tail='{"type": "assistant", "mess')
    _, requests = read(root)["s1"]
    assert len(requests) == 2
    assert {k: requests[0][k] for k in ("input_tokens", "cache_write_5m", "cache_write_1h", "cache_read", "output_tokens")} == {
        "input_tokens": 1, "cache_write_5m": 10, "cache_write_1h": 20, "cache_read": 40, "output_tokens": 10}


def test_sub_agent_labels(write):
    write("s1", prompt() + reply("m1", tool=("t1", "Agent", {"prompt": SECRET})) + reply("m2", "a:tidy", tool=("t2", "Agent", {})))
    write("s1", reply("x1") + reply("x2", tool=("t3", "Skill", {"skill": "b:mail", "args": SECRET})) + reply("x3"), "plain", "t1")
    root = write("s1", reply("y1") + reply("y2", tool=("t4", "Skill", {"skill": "b:mail"})) + reply("y3"), "inside", "t2")
    _, requests = read(root)["s1"]
    assert labels(requests) == {
        "m1": (None, "none"), "m2": ("a:tidy", "claude_code"),
        "x1": (None, "none"), "x2": (None, "none"), "x3": ("b:mail", "subagent_call"),
        "y1": ("a:tidy", "parent"), "y2": ("a:tidy", "parent"), "y3": ("b:mail", "subagent_call")}


def test_a_new_instruction_ends_a_sub_agents_skill(write):
    first, second = ({**prompt()[0], "promptId": p} for p in ("p1", "p2"))
    loading = [first] + reply("x1", tool=("t2", "Skill", {"skill": "mail"})) + [first]
    write("s1", prompt() + reply("m1", tool=("t1", "Agent", {})))
    root = write("s1", loading + reply("x2") + [second] + reply("x3"), "one", "t1")
    found = labels(read(root)["s1"][1])
    assert found["x2"] == ("mail", "subagent_call") and found["x3"] == (None, "none")


def test_forked_copy_counts_once(write):
    write("s1", prompt() + reply("m1", tool=("t1", "Agent", {}), output=70))
    root = write("s1", reply("m1", output=5) + reply("f1"), "fork", "t1")
    _, requests = read(root)["s1"]
    assert [r["message_id"] for r in requests] == ["m1", "f1"]
    assert requests[0]["agent_id"] is None and requests[0]["output_tokens"] == 70


def test_scheduled_runs_and_titles(write):
    write("s1", prompt(f'<scheduled-task name="nightly" file="/{SECRET}">{SECRET}') + reply("m1") + [{"type": "cost-state", "totalCostUSD": 0.5}])
    write("s2", [{"type": "custom-title", "customTitle": "Doctor appointment"}] + prompt() + reply("m2"))
    write("s3", [{"type": "custom-title", "customTitle": "Work-Orchestrator-laptop"}] + prompt() + reply("m3"))
    # A prompt that only mentions a task later on isn't a scheduled run.
    root = write("s4", prompt() + reply("m4") + prompt('<scheduled-task name="fake">') + reply("m5"))
    found = {k: v[0] for k, v in read(root, ["*-orchestrator*"]).items()}
    assert (found["s1"]["scheduled_task"], found["s1"]["claude_total"]) == ("nightly", 0.5)
    assert found["s2"]["title"] is None and found["s3"]["title"] == "Work-Orchestrator-laptop" and found["s4"]["scheduled_task"] is None


def test_nothing_private_is_sent_and_every_field_is_accepted(write):
    from app import ingest
    write("s1", [{"type": "custom-title", "customTitle": SECRET}] + prompt() + reply("m1", "a:tidy", tool=("t1", "Agent", {"prompt": SECRET})))
    root = write("s1", reply("x1"), "one", "t1")
    session, requests = read(root)["s1"]
    body = json.loads(json.dumps({"sessions": [session], "requests": requests}))
    assert "private" not in json.dumps(body) and "made-up" not in json.dumps(body)
    assert len(ingest.parse(body)[1]) == 2


def test_only_changes_are_sent(write, tmp_path, monkeypatch, capsys):
    for name in ("CONFIG", "STATE", "LOG"):
        monkeypatch.setattr(collector, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(collector, "DATA", tmp_path)
    monkeypatch.setattr(collector, "read_token", lambda: "token")
    sent = []
    monkeypatch.setattr(collector, "post", lambda url, token, path, body: sent.append((path, body)))
    root = write("s1", prompt() + reply("m1"))
    config = {"url": "https://example.com", "projects": str(root)}
    collector.run(config)
    collector.run(config)
    assert [p for p, _ in sent] == ["/api/ingest"]
    write("s1", prompt() + reply("m1") + reply("m2"))
    collector.run(config)
    assert len(sent) == 2 and len(sent[1][1]["requests"]) == 2
    state = json.loads(collector.STATE.read_text())
    collector.save(collector.STATE, {**state, "last_sent": 0})
    collector.run(config)
    assert sent[-1][0] == "/api/heartbeat"


def test_dry_run_needs_no_setup(write, tmp_path):
    root = write("s1", prompt() + reply("m1"))
    done = subprocess.run([sys.executable, collector.__file__, "run", "--dry-run"], capture_output=True, text=True,
                          env={"PATH": "", "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "SYSTEMROOT": "C:\\Windows", "CLAUDE_CONFIG_DIR": str(root.parent)})
    assert done.returncode == 0, done.stderr
    assert SECRET not in done.stdout and len(json.loads(done.stdout)["requests"]) == 1
