import pytest
from conftest import PASSWORD, request, send, session
from app.names import canonical


def by_skill(report):
    return {s["skill"]: round(s["cost"], 6) for s in report["skills"]}


# ---------- nothing without a login ----------

@pytest.mark.parametrize("path", ["/", "/settings", "/anything", "/static/app.js", "/static/common.js", "/static/../app/main.py"])
def test_pages_need_a_login(visitor, path):
    answer = visitor.get(path)
    assert answer.status_code in (303, 401) and "cost" not in answer.text.lower()


@pytest.mark.parametrize("path", ["/api/usage", "/api/settings", "/api/other"])
def test_data_needs_a_login(visitor, path):
    assert visitor.get(path).status_code == 401


def test_changes_need_a_login_and_the_same_site(visitor, browser):
    assert visitor.post("/api/settings", json={"action": "add_computer", "name": "x"}).status_code == 401
    answer = browser.http.post("/api/settings", json={"action": "add_computer", "name": "x"}, headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403


def test_forged_and_expired_cookies_are_refused(visitor):
    from app import auth
    for cookie in ("", "9999999999.bad", "9999999999." + "é", auth.make_cookie("another key" * 5), auth.make_cookie("k" * 40, now=1)):
        visitor.cookies.clear()
        assert visitor.get("/api/usage", headers={"Cookie": f"{auth.COOKIE}={cookie}".encode()}).status_code == 401


def test_login_cookie_and_attempt_limit(visitor):
    visitor.headers["Origin"] = "http://localhost"
    for _ in range(5):
        assert visitor.post("/login", data={"password": "wrong"}).status_code == 401
    assert visitor.post("/login", data={"password": PASSWORD}).status_code == 429
    good = visitor.post("/login", data={"password": PASSWORD}, headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
    assert good.status_code == 303
    assert "httponly" in good.headers["set-cookie"].lower() and "samesite=strict" in good.headers["set-cookie"].lower()


def test_security_headers(visitor):
    headers = visitor.get("/login").headers
    assert "default-src 'none'" in headers["content-security-policy"] and headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "same-origin"  # "no-referrer" would hide Origin and block every login
    assert visitor.get("/api/health").json() == {"ok": True}


def test_every_page_says_the_feature_has_moved(visitor, browser):
    visitor.headers["Origin"] = "http://localhost"
    pages = [visitor.get("/login"), visitor.post("/login", data={"password": "wrong"}), browser.http.get("/"), browser.http.get("/settings")]
    for page in pages:
        assert "⚠️ This feature has now moved to my <a" in page.text and ">Mission Control fork</a>." in page.text
        assert 'href="https://github.com/joeflack4/mission-control-center" target="_blank" rel="noopener noreferrer"' in page.text
        assert "{{notice}}" not in page.text


# ---------- receiving data ----------

def test_tokens(visitor, browser):
    a = browser.add("Laptop")
    assert send(visitor, "nonsense").status_code == 401
    assert send(visitor, a["token"][:-1] + "!").status_code == 401
    assert send(visitor, a["token"]).status_code == 200
    fresh = browser.change("replace_token", id=a["id"]).json()["token"]
    assert send(visitor, a["token"]).status_code == 401 and send(visitor, fresh).status_code == 200
    browser.change("revoke_computer", id=a["id"])
    assert send(visitor, fresh).status_code == 401
    assert a["token"] not in browser.http.get("/api/settings").text


def test_unexpected_fields_are_refused(visitor, browser):
    token = browser.add("Laptop")["token"]
    assert send(visitor, token, [session("s1", prompt="private words")]).status_code == 400
    assert send(visitor, token, [session("s1")], [request("m1", "s1", cwd="/private")]).status_code == 400
    assert send(visitor, token, [session("s1")], [request("m1", "s1", output=-5)]).status_code == 400
    assert send(visitor, token, [], [request("m1", "unknown-session")]).status_code == 400
    assert browser.usage()["total"]["requests"] == 0


def test_prices(visitor, browser):
    token = browser.add("Laptop")["token"]
    million = 1_000_000
    rows = [
        request("a", "s", output=0, input_tokens=million, cache_write_5m=million, cache_write_1h=million, cache_read=million),  # 4+5+8+0.20
        request("b", "s", speed="fast", output=million),                                  # 40
        request("c", "s", us_only=True, output=million),                                  # 22
        request("d", "s", model="claude-haiku-5-5", output=million),                      # 0.50
        request("e", "s", model="claude-haiku-5-5", output=million, cache_read=100_001),  # (0.50 + 0.00100001) * 5
        request("f", "s", model="claude-haiku-4-5-20251001", output=million),             # 5
        request("g", "s", output=0, web_searches=3),                                      # 0.03
        request("h", "s", model="claude-future-9", output=million),                       # unknown: $0 and a warning
    ]
    assert send(visitor, token, [session("s")], rows).status_code == 200
    report = browser.usage()
    assert report["total"]["cost"] == pytest.approx(17.2 + 40 + 22 + 0.5 + 2.50500005 + 5 + 0.03)
    assert report["unpriced"] == ["claude-future-9"]


# ---------- two computers ----------

def test_two_computers_add_up_and_can_be_split(visitor, browser):
    a, b = browser.add("Computer A"), browser.add("Computer B")
    send(visitor, a["token"], [session("sa")], [request("a1", "sa", "tidy-notes:tidy-notes"), request("a2", "sa")])
    send(visitor, b["token"], [session("sb")], [request("b1", "sb", "Tidy-Notes"), request("b2", "sb", "/tidy-notes", 50_000)])
    report = browser.usage()
    assert by_skill(report) == {"tidy-notes": 5.0, None: 2.0}
    skill = report["skills"][0]
    assert [(c["id"], c["name"], c["cost"]) for c in skill["computers"]] == [(b["id"], "Computer B", 3.0), (a["id"], "Computer A", 2.0)]
    assert sum(s["share"] for s in report["skills"]) == pytest.approx(1)
    assert by_skill(browser.usage(computer=b["id"])) == {"tidy-notes": 3.0}


def test_same_message_never_counts_twice(visitor, browser):
    a, b = browser.add("Computer A"), browser.add("Computer B")
    rows = [request("m1", "s1", "tidy-notes"), request("m2", "s1")]
    for token in (a["token"], a["token"], b["token"], b["token"], a["token"]):
        assert send(visitor, token, [session("s1")], rows).status_code == 200
    report = browser.usage()
    assert report["total"]["cost"] == 4.0 and report["total"]["requests"] == 2
    assert {c["id"] for s in report["skills"] for c in s["computers"]} == {a["id"]}
    # A copied conversation (a fork) repeats old messages under a new session ID.
    send(visitor, a["token"], [session("fork")], [{**r, "session_id": "fork"} for r in rows] + [request("m3", "fork")])
    assert browser.usage()["total"]["cost"] == 6.0
    # The same computer may correct its own message, for example after a live reply finishes.
    send(visitor, a["token"], [session("s1")], [request("m1", "s1", "tidy-notes", 200_000)])
    assert browser.usage()["total"]["cost"] == 8.0


def test_renaming_a_computer_keeps_its_history(visitor, browser):
    a = browser.add("Old name")
    send(visitor, a["token"], [session("s")], [request("m", "s", "x")])
    browser.change("rename_computer", id=a["id"], name="New name")
    assert browser.usage()["skills"][0]["computers"][0]["name"] == "New name"


# ---------- names and runs ----------

def test_canonical_names():
    assert {canonical(n, {}) for n in ("a:tidy", "/tidy", " Tidy ", "tidy")} == {"tidy"}
    assert canonical("", {}) is None and canonical(None, {}) is None
    assert canonical("other:tidy", {"other:tidy": "other-tidy"}) == "other-tidy" and canonical("a:tidy", {"other:tidy": "other-tidy"}) == "tidy"


def test_alias_changes_past_usage(visitor, browser):
    token = browser.add("A")["token"]
    send(visitor, token, [session("s")], [request("1", "s", "old-name"), request("2", "s", "new-name")])
    browser.change("set_alias", alias="Old-Name", skill="new-name")
    assert by_skill(browser.usage()) == {"new-name": 4.0}
    browser.change("delete_alias", alias="old-name")
    assert by_skill(browser.usage()) == {"new-name": 2.0, "old-name": 2.0}


def test_scheduled_runs(visitor, browser):
    token = browser.add("A")["token"]
    send(visitor, token, [session("s", scheduled_task="nightly", title="nightly", claude_total=6.0), session("chat")], [
        request("1", "s"), request("2", "s", "plan:plan", ts="2030-01-05T10:01:00Z"), request("3", "s", "mail", ts="2030-01-05T10:02:00Z"),
        request("4", "chat", "mail")])
    whole = browser.usage()
    assert by_skill(whole) == {"plan": 6.0, "mail": 2.0}
    assert by_skill(browser.usage(mode="label")) == {None: 2.0, "plan": 2.0, "mail": 4.0}
    run = whole["runs"][0]
    assert (run["skill"], run["cost"], run["labelled"], run["claude_total"]) == ("plan", 6.0, 4.0, 6.0)
    browser.change("set_task", task="nightly", skill="mail")
    assert by_skill(browser.usage()) == {"mail": 8.0}


def test_colours_stay_with_their_skill(visitor, browser):
    token = browser.add("A")["token"]
    send(visitor, token, [session("s")], [request(f"m{i}", "s", f"skill-{i}", 100_000 - i * 1000) for i in range(10)])
    before = {s["skill"]: s["slot"] for s in browser.usage()["skills"]}
    assert sorted(v for v in before.values() if v) == list(range(1, 9)) and before["skill-9"] is None
    send(visitor, token, [session("s")], [request("big", "s", "skill-9", 900_000)])
    after = {s["skill"]: s["slot"] for s in browser.usage()["skills"]}
    assert after["skill-9"] == before["skill-7"] and after["skill-7"] is None  # it took the place of the one that dropped out
    assert all(after[f"skill-{i}"] == before[f"skill-{i}"] for i in range(7))


def test_filters_and_day_boundaries(visitor, browser):
    token = browser.add("A")["token"]
    send(visitor, token, [session("s", title="team-orchestrator")], [request("1", "s", "x", ts="2030-01-05T03:00:00Z")])
    assert browser.usage(tz="UTC")["daily"][0]["day"] == "2030-01-05"
    assert browser.usage(tz="America/New_York")["daily"][0]["day"] == "2030-01-04"
    assert browser.usage(session="team-orchestrator")["total"]["cost"] == 2 and browser.usage(session="nope")["total"]["cost"] == 0
    assert browser.http.get("/api/usage?tz=../etc").status_code == 400 and browser.http.get("/api/usage?days=x").status_code == 400


# ---------- cloud telemetry ----------

def otlp(session_id, points, temporality=1):
    def point(value, start, end, **attributes):
        names = {"session.id": session_id, "model": "claude-opus-5-5", **{k.replace("_", "."): v for k, v in attributes.items()}}
        return {"attributes": [{"key": k, "value": {"stringValue": v}} for k, v in names.items()],
                "startTimeUnixNano": str(start * 10**9), "timeUnixNano": str(end * 10**9), "asDouble": value}
    metrics = [{"name": f"claude_code.{name}.usage", "sum": {"aggregationTemporality": temporality, "dataPoints": [point(v, s, e, **a)]}}
               for name, v, s, e, a in points]
    return {"resourceMetrics": [{"resource": {"attributes": [{"key": "user.email", "value": {"stringValue": "nobody@example.com"}}]},
                                 "scopeMetrics": [{"metrics": metrics + [{"name": "claude_code.session.count", "sum": {}}]}]}]}


def test_cloud_metrics(visitor, browser):
    token = browser.add("Cloud", "telemetry")["token"]
    post = lambda body, t=token: visitor.post("/v1/metrics", json=body, headers={"Authorization": f"Bearer {t}"})
    start = 1893838000
    body = otlp("cloud-1", [("cost", 1.5, start, start + 60, {"skill_name": "a:tidy"}), ("token", 900, start, start + 60, {"skill_name": "a:tidy", "type": "output"})])
    assert post(body).status_code == 200 and post(body).status_code == 200  # a retry must not add anything
    post(otlp("cloud-1", [("cost", 0.5, start + 60, start + 120, {"skill_name": "a:tidy"})]))
    report = browser.usage()
    assert by_skill(report) == {"tidy": 2.0} and report["total"]["output"] == 900
    # Running totals replace earlier ones instead of adding to them.
    for value, end in ((1, 60), (3, 120), (3, 120)):
        post(otlp("cloud-2", [("cost", value, start, start + end, {})], temporality=2))
    assert browser.usage()["total"]["cost"] == 5.0
    assert post({"resourceMetrics": "x"}).status_code == 400 and post(body, browser.add("Laptop")["token"]).status_code == 401


def test_a_session_seen_both_ways_counts_once(visitor, browser):
    laptop, cloud = browser.add("Laptop")["token"], browser.add("Cloud", "telemetry")["token"]
    visitor.post("/v1/metrics", json=otlp("s1", [("cost", 2, 1893838000, 1893838060, {})]), headers={"Authorization": f"Bearer {cloud}"})
    send(visitor, laptop, [session("s1")], [request("m", "s1")])
    assert browser.usage()["total"]["cost"] == 2.0
