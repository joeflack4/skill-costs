"""Check and store what computers send. Anything not listed here is refused, so stray private data can't get in."""
import hashlib, json, re
from datetime import datetime, timezone

MAX_BODY = 4_000_000
ID = re.compile(r"[A-Za-z0-9_.:-]{1,120}")
NAME = re.compile(r"[^\x00-\x1f]{1,120}")
TOKENS = ("input_tokens", "cache_write_5m", "cache_write_1h", "cache_read", "output_tokens", "web_searches")
REQUEST_FIELDS = {"message_id", "session_id", "agent_id", "ts", "model", "speed", "us_only", "skill", "label_source", *TOKENS}
SESSION_FIELDS = {"session_id", "title", "scheduled_task", "started_at", "claude_total"}
SOURCES = {"claude_code", "subagent_call", "parent", "none"}


class Bad(ValueError):
    pass


def _text(row, key, pattern, optional=False):
    value = row.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Bad(f"bad {key}")
    return value


def _time(row, key):
    try:
        when = datetime.fromisoformat(str(row.get(key)).replace("Z", "+00:00"))
    except ValueError:
        raise Bad(f"bad {key}") from None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def model_name(name: str) -> str:
    """'claude-haiku-4-5-20251001' and 'claude-opus-5-5[1m]' are priced as the plain model."""
    return re.sub(r"(\[[^\]]*\]|-\d{8})+$", "", name)


def parse(body):
    if not isinstance(body, dict) or set(body) - {"sessions", "requests"}:
        raise Bad("unexpected fields")
    sessions, requests = [], []
    for row in body.get("sessions") or []:
        if not isinstance(row, dict) or set(row) - SESSION_FIELDS:
            raise Bad("unexpected session fields")
        total = row.get("claude_total")
        if total is not None and (isinstance(total, bool) or not isinstance(total, (int, float)) or not 0 <= total < 1e7):
            raise Bad("bad claude_total")
        sessions.append(dict(session_id=_text(row, "session_id", ID), title=_text(row, "title", NAME, True),
                             scheduled_task=_text(row, "scheduled_task", NAME, True),
                             started_at=_time(row, "started_at"), claude_total=total))
    for row in body.get("requests") or []:
        if not isinstance(row, dict) or set(row) - REQUEST_FIELDS:
            raise Bad("unexpected request fields")
        out = dict(message_id=_text(row, "message_id", ID), session_id=_text(row, "session_id", ID),
                   agent_id=_text(row, "agent_id", ID, True), ts=_time(row, "ts"),
                   model=model_name(_text(row, "model", NAME)), speed=_text(row, "speed", ID, True) or "standard",
                   us_only=row.get("us_only") is True, skill=_text(row, "skill", NAME, True),
                   label_source=row.get("label_source"))
        if out["label_source"] not in SOURCES:
            raise Bad("bad label_source")
        for key in TOKENS:
            value = row.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 10**10:
                raise Bad(f"bad {key}")
            out[key] = value
        requests.append(out)
    return sessions, requests


def store(db, computer_id, sessions, requests):
    """Safe to repeat. The first computer to report a message keeps it; a second report never adds to the total."""
    with db.cursor() as cur:
        for s in sessions:
            cur.execute(
                """insert into sessions (session_id, computer_id, title, scheduled_task, started_at, claude_total)
                   values (%(session_id)s, %(computer)s, %(title)s, %(scheduled_task)s, %(started_at)s, %(claude_total)s)
                   on conflict (session_id) do update set title = excluded.title, scheduled_task = excluded.scheduled_task,
                     started_at = least(sessions.started_at, excluded.started_at), claude_total = excluded.claude_total
                   where sessions.computer_id = excluded.computer_id""", {**s, "computer": computer_id})
        if requests:
            columns = list(requests[0])
            cur.executemany(
                f"""insert into requests (computer_id, {", ".join(columns)})
                    values (%(computer)s, {", ".join(f"%({c})s" for c in columns)})
                    on conflict (message_id) do update set
                      {", ".join(f"{c} = excluded.{c}" for c in columns if c != "message_id")}
                    where requests.computer_id = excluded.computer_id and requests.session_id = excluded.session_id""",
                [{**r, "computer": computer_id} for r in requests])


def _attributes(items):
    out = {}
    for item in items or []:
        value = item.get("value") or {}
        out[item.get("key")] = next(iter(value.values()), None)
    return out


def parse_otlp(body):
    """Read Claude Code's cost and token counters from an OTLP/JSON metrics export. Everything else is dropped."""
    points = []
    try:
        for resource in body.get("resourceMetrics") or []:
            for scope in resource.get("scopeMetrics") or []:
                for metric in scope.get("metrics") or []:
                    name, total = metric.get("name"), metric.get("sum") or {}
                    if name not in ("claude_code.cost.usage", "claude_code.token.usage"):
                        continue
                    cumulative = str(total.get("aggregationTemporality")) in ("2", "AGGREGATION_TEMPORALITY_CUMULATIVE")
                    for p in total.get("dataPoints") or []:
                        a = _attributes(p.get("attributes"))
                        kind = "cost" if name.endswith("cost.usage") else a.get("type")
                        session = a.get("ccr.session.id") or a.get("session.id")
                        value = float(p.get("asDouble", p.get("asInt", 0)))
                        if kind not in ("cost", "input", "output", "cacheRead", "cacheCreation") or not session or not 0 <= value < 1e12:
                            continue
                        if not ID.fullmatch(str(session)):
                            raise Bad("bad session id")
                        start, end = str(p.get("startTimeUnixNano", "")), str(p.get("timeUnixNano", ""))
                        series = json.dumps([name, sorted((str(k), str(v)) for k, v in a.items()), start] + ([] if cumulative else [end]))
                        skill = a.get("skill.name")
                        points.append(dict(
                            point_key=hashlib.sha256(series.encode()).hexdigest(), session_id=str(session),
                            ts=datetime.fromtimestamp(int(end) / 1e9, timezone.utc), model=model_name(str(a.get("model") or "unknown"))[:120],
                            skill=str(skill)[:120] if skill else None, kind=kind, value=value))
    except (AttributeError, TypeError, ValueError, OverflowError, OSError) as error:
        raise Bad("not an OTLP JSON metrics export") from error
    return points


def store_points(db, computer_id, points):
    with db.cursor() as cur:
        cur.executemany(
            """insert into telemetry_points (point_key, computer_id, session_id, ts, model, skill, kind, value)
               values (%(point_key)s, %(computer)s, %(session_id)s, %(ts)s, %(model)s, %(skill)s, %(kind)s, %(value)s)
               on conflict (point_key) do update set value = greatest(telemetry_points.value, excluded.value),
                 ts = greatest(telemetry_points.ts, excluded.ts)
               where telemetry_points.computer_id = excluded.computer_id""",
            [{**p, "computer": computer_id} for p in points])
