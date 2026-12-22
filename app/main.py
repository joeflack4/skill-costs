"""The hosted part: receives usage from collectors and shows it behind a login."""
import json, os, re, secrets, threading
from contextlib import contextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, ingest, report
from .names import full_name

HERE = Path(__file__).parent
NOTICE = (HERE / "templates" / "_moved.html").read_text().strip()  # shown at the top of every page
PAGES = {name: (HERE / "templates" / f"{name}.html").read_text().replace("{{notice}}", NOTICE) for name in ("login", "index", "settings")}
PUBLIC = {"/login", "/api/health", "/robots.txt"}
BY_TOKEN = {"/api/ingest", "/api/heartbeat", "/v1/metrics"}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Strict-Transport-Security": "max-age=31536000", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",  # "no-referrer" makes browsers send "Origin: null", which breaks login
    "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store",
}


class Store:
    """Database access, plus a cache so that an open dashboard doesn't keep a sleeping database awake."""

    def __init__(self, url):
        self.url, self.ready, self.cache, self.version, self.lock = url, False, {}, 0, threading.Lock()

    @contextmanager
    def connect(self):
        # No prepared statements: hosted databases often sit behind a connection pooler that doesn't keep them.
        with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=20, prepare_threshold=None) as db:
            with self.lock:
                if not self.ready:
                    db.execute("select pg_advisory_xact_lock(7231)")
                    db.execute((HERE / "schema.sql").read_text())
                    db.commit()
                    self.ready = True
            yield db

    def changed(self):
        self.version += 1
        self.cache.clear()

    def report(self, key, make):
        if key not in self.cache:
            version = self.version
            with self.connect() as db:
                value = make(db)
            if version != self.version:
                return value
            if len(self.cache) > 50:
                self.cache.clear()
            self.cache[key] = value
        return self.cache[key]


def client_address(request):
    # Cloud Run adds the real address as the last entry; earlier ones can be invented by the caller.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[-1].strip() or (request.client.host if request.client else "?")


class Guard:
    """Nothing but the login page, its assets and the health check is reachable without a login or a computer token."""

    def __init__(self, app, key, secure):
        self.app, self.key, self.secure = app, key, secure

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message["headers"]}
                message["headers"] += [(k.lower().encode(), v.encode()) for k, v in HEADERS.items() if k.lower().encode() not in names]
            await send(message)

        path, headers = scope["path"], {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        open_path = path in PUBLIC or path in BY_TOKEN or path in ("/static/app.css", "/static/theme.js")
        cookies = dict(c.strip().partition("=")[::2] for c in headers.get("cookie", "").split(";"))
        if not open_path and not auth.valid_cookie(cookies.get(auth.COOKIE), self.key):
            response = (JSONResponse({"error": "login required"}, 401) if path.startswith(("/api", "/static"))
                        else RedirectResponse("/login", 303))
            return await response(scope, receive, send_with_headers)
        # A browser sends Origin with every form post. Refusing other sites stops forged requests.
        origin = headers.get("origin")
        if scope["method"] not in ("GET", "HEAD") and path not in BY_TOKEN and (
                not origin or origin.split("://")[-1] != headers.get("host")):
            return await PlainTextResponse("wrong origin", 403)(scope, receive, send_with_headers)
        await self.app(scope, receive, send_with_headers)


def create_app(database_url=None, password_hash=None, session_key=None, secure=None):
    store = Store(database_url or os.environ["DATABASE_URL"].strip())
    password_hash = password_hash or os.environ["DASHBOARD_PASSWORD_HASH"]
    session_key = (session_key or os.environ["SESSION_KEY"]).strip()
    if len(session_key) < 32:
        raise RuntimeError("SESSION_KEY is too short")
    secure = os.environ.get("INSECURE_COOKIES") != "1" if secure is None else secure
    attempts = auth.Attempts()

    async def health(request):
        return JSONResponse({"ok": True})

    async def robots(request):
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    async def login(request):
        if request.method == "GET":
            return HTMLResponse(PAGES["login"].replace("{{message}}", ""))
        who = client_address(request)
        body = await read_body(request, 5000)
        if attempts.blocked(who):
            return HTMLResponse(PAGES["login"].replace("{{message}}", "Too many tries. Wait 15 minutes."), 429)
        from urllib.parse import parse_qs
        password = parse_qs((body or b"").decode("utf-8", "replace")).get("password", [""])[0]
        if not await run_in_threadpool(auth.check_password, password, password_hash):
            attempts.fail(who)
            return HTMLResponse(PAGES["login"].replace("{{message}}", "That password isn’t right."), 401)
        response = RedirectResponse("/", 303)
        response.set_cookie(auth.COOKIE, auth.make_cookie(session_key), max_age=auth.COOKIE_SECONDS,
                            httponly=True, secure=secure, samesite="strict")
        return response

    async def logout(request):
        response = RedirectResponse("/login", 303)
        response.delete_cookie(auth.COOKIE)
        return response

    async def page(request):
        return HTMLResponse(PAGES["settings" if request.url.path == "/settings" else "index"])

    async def read_body(request, limit):
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                return None
        return data

    def computer_for(db, request, kind):
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        row = db.execute("select id from computers where token_hash = %s and kind = %s and not revoked",
                         (auth.hash_token(token), kind)).fetchone()
        return row and row["id"]

    async def receive(request):
        kind = "telemetry" if request.url.path == "/v1/metrics" else "collector"
        # Refuse obvious junk before touching the database.
        if not re.fullmatch(r"Bearer sc_[A-Za-z0-9-]+_[A-Za-z0-9_-]{43}", request.headers.get("authorization", "")):
            return JSONResponse({"error": "bad token"}, 401)
        raw = await read_body(request, ingest.MAX_BODY)
        if raw is None:
            return JSONResponse({"error": "too large"}, 413)

        def work():
            with store.connect() as db:
                computer = computer_for(db, request, kind)
                if not computer:
                    return JSONResponse({"error": "bad token"}, 401)
                try:
                    body = json.loads(raw or b"{}")
                    if kind == "telemetry":
                        points = ingest.parse_otlp(body)
                        ingest.store_points(db, computer, points)
                        done = {}
                    else:
                        sessions, requests = ingest.parse(body)
                        ingest.store(db, computer, sessions, requests)
                        done = {"sessions": len(sessions), "requests": len(requests)}
                except (ValueError, psycopg.errors.ForeignKeyViolation) as error:
                    db.rollback()
                    return JSONResponse({"error": str(error) if isinstance(error, ingest.Bad) else "bad request"}, 400)
                db.execute("update computers set last_seen = now() where id = %s", (computer,))
            store.changed()
            return JSONResponse(done)
        return await run_in_threadpool(work)

    async def usage(request):
        q = request.query_params
        try:
            days = min(max(int(q.get("days", 30)), 0), 3660)
            tz = q.get("tz", "UTC")
            ZoneInfo(tz)
        except (ValueError, KeyError, OSError):
            return JSONResponse({"error": "bad filter"}, 400)
        from datetime import datetime
        args = dict(days=days, tz=tz, computer=q.get("computer") or None, session=q.get("session") or None, whole_runs=q.get("mode") != "label")
        key = (str(datetime.now(ZoneInfo(tz)).date()), *args.values())
        return JSONResponse(await run_in_threadpool(store.report, key, lambda db: report.build(db, **args)))

    async def settings(request):
        def make(db):
            aliases, tasks = report.load_names(db)
            return dict(aliases=aliases, tasks=tasks, **report.status(db), **dict(
                known_tasks=[r["t"] for r in db.execute("select distinct scheduled_task t from sessions where scheduled_task is not null order by 1")],
                known_skills=sorted({full_name(r["s"]) for r in db.execute("select distinct skill s from usage_facts where skill is not null")})))
        return JSONResponse(await run_in_threadpool(store.report, "settings", make))

    async def change(request):
        raw = await read_body(request, 5000)
        try:
            body = json.loads(raw)
            action = body["action"]
            text = lambda key: ingest._text(body, key, ingest.NAME).strip()
            def work():
                result = {"ok": True}
                with store.connect() as db:
                    if action == "add_computer":
                        kind = body.get("kind", "collector")
                        if kind not in ("collector", "telemetry"):
                            raise ingest.Bad("bad kind")
                        new_id = "c" + secrets.token_hex(5)
                        result["token"], hashed = auth.new_token(new_id)
                        result["id"] = new_id
                        db.execute("insert into computers (id, name, kind, token_hash) values (%s, %s, %s, %s)", (new_id, text("name"), kind, hashed))
                    elif action == "rename_computer":
                        db.execute("update computers set name = %s where id = %s", (text("name"), text("id")))
                    elif action == "replace_token":
                        result["token"], hashed = auth.new_token(text("id"))
                        if not db.execute("update computers set token_hash = %s, revoked = false where id = %s", (hashed, text("id"))).rowcount:
                            raise ingest.Bad("no such computer")
                    elif action == "revoke_computer":
                        db.execute("update computers set revoked = true where id = %s", (text("id"),))
                    elif action == "set_alias":
                        db.execute("insert into skill_aliases values (%s, %s) on conflict (alias) do update set skill = excluded.skill",
                                   (full_name(text("alias")), full_name(text("skill"))))
                    elif action == "delete_alias":
                        db.execute("delete from skill_aliases where alias = %s", (text("alias"),))
                    elif action == "set_task":
                        db.execute("insert into task_skills values (%s, %s) on conflict (task) do update set skill = excluded.skill",
                                   (text("task"), full_name(text("skill"))))
                    elif action == "delete_task":
                        db.execute("delete from task_skills where task = %s", (text("task"),))
                    else:
                        raise ingest.Bad("unknown action")
                store.changed()
                return result
            return JSONResponse(await run_in_threadpool(work))
        except (ValueError, KeyError, TypeError) as error:
            return JSONResponse({"error": str(error) if isinstance(error, ingest.Bad) else "bad request"}, 400)

    return Starlette(
        routes=[
            Route("/api/health", health), Route("/robots.txt", robots), Route("/login", login, methods=["GET", "POST"]),
            Route("/logout", logout, methods=["POST"]), Route("/", page), Route("/settings", page),
            Route("/api/ingest", receive, methods=["POST"]), Route("/api/heartbeat", receive, methods=["POST"]),
            Route("/v1/metrics", receive, methods=["POST"]), Route("/api/usage", usage),
            Route("/api/settings", settings), Route("/api/settings", change, methods=["POST"]),
            Mount("/static", StaticFiles(directory=HERE / "static")),
        ],
        middleware=[Middleware(Guard, key=session_key, secure=secure)])
