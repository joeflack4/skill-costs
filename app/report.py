"""Turn stored usage into what the dashboard shows. Every request lands in exactly one skill (or 'no skill')."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .names import canonical

SLOTS = 8
FIELDS = ("cost", "requests", "input", "cache_write", "cache_read", "output")


def _facts(db, since, tz, computer, session):
    return db.execute(
        """select (ts at time zone %(tz)s)::date as day, computer_id, session_id, skill, model, bool_or(unpriced) as unpriced,
                  sum(cost)::float8 as cost, sum(requests)::int as requests, sum(input_tokens)::float8 as input,
                  sum(cache_write)::float8 as cache_write, sum(cache_read)::float8 as cache_read,
                  sum(output_tokens)::float8 as output, min(ts) as first_ts, max(ts) as last_ts
           from usage_facts
           where (%(since)s::timestamptz is null or ts >= %(since)s) and (%(computer)s::text is null or computer_id = %(computer)s)
             and (%(session)s::text is null or session_id in (select session_id from sessions where title = %(session)s))
           group by 1, 2, 3, 4, 5""",
        dict(tz=tz, since=since, computer=computer, session=session)).fetchall()


def load_names(db):
    return ({r["alias"]: r["skill"] for r in db.execute("select * from skill_aliases")},
            {r["task"]: r["skill"] for r in db.execute("select * from task_skills")})


def run_skills(db, aliases, tasks):
    """The skill a scheduled session exists to run: the one set for its task, else the first skill it used."""
    rows = db.execute(
        """select s.session_id, s.scheduled_task,
                  (select r.skill from requests r where r.session_id = s.session_id and r.skill is not null
                   order by (r.agent_id is not null), r.ts limit 1) as first_skill
           from sessions s where s.scheduled_task is not null""").fetchall()
    out = {r["session_id"]: canonical(tasks.get(r["scheduled_task"]) or r["first_skill"], aliases) for r in rows}
    return {k: v for k, v in out.items() if v}


def colors(db, totals):
    """Up to 8 skills own a colour. A skill keeps its colour until it drops out of the all-time top 8."""
    have = {r["skill"]: r["slot"] for r in db.execute("select skill, slot from skill_colors")}
    top = [s for s, _ in sorted(totals.items(), key=lambda x: (-x[1], x[0])) if s][:SLOTS]
    keep = {s: n for s, n in have.items() if s in top}
    free = [n for n in range(1, SLOTS + 1) if n not in keep.values()]
    new = dict(keep)
    for skill in top:
        if skill not in new:
            new[skill] = free.pop(0)
    if new != have:
        with db.transaction():
            db.execute("lock table skill_colors in exclusive mode")
            db.execute("delete from skill_colors")
            for skill, slot in new.items():
                db.execute("insert into skill_colors values (%s, %s)", (skill, slot))
    return new


def build(db, days=30, tz="UTC", computer=None, session=None, whole_runs=True, now=None):
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(tz)
    since = None
    if days:
        since = datetime.combine((now.astimezone(zone) - timedelta(days=days - 1)).date(), datetime.min.time(), zone)
    aliases, tasks = load_names(db)
    runs_for = run_skills(db, aliases, tasks)

    def owner(row):
        return (runs_for.get(row["session_id"]) if whole_runs else None) or canonical(row["skill"], aliases)

    everything = defaultdict(float)
    for row in _facts(db, None, tz, None, None):
        everything[owner(row) or ""] += row["cost"]
    slot = colors(db, everything)

    names = {r["id"]: r["name"] for r in db.execute("select id, name from computers")}
    blank = lambda: dict.fromkeys(FIELDS, 0)
    total, skills, per_computer, daily, unpriced = blank(), defaultdict(blank), defaultdict(blank), defaultdict(float), set()
    last_used, run_rows = {}, {}
    info = {r["session_id"]: r for r in db.execute("select *, claude_total::float8 as claude from sessions")}
    for row in _facts(db, since, tz, computer, session):
        skill = owner(row)
        if row["unpriced"]:
            unpriced.add(row["model"])
        targets = [total, skills[skill], per_computer[skill, row["computer_id"]]]
        meta = info.get(row["session_id"])
        if meta and meta["scheduled_task"]:
            run = run_rows.setdefault(row["session_id"], dict(
                task=meta["scheduled_task"], skill=runs_for.get(row["session_id"]), computer=names[meta["computer_id"]],
                started=meta["started_at"].isoformat(), models=set(), claude_total=meta["claude"], labelled=0, **blank()))
            run["models"].add(row["model"])
            run["labelled"] += row["cost"] if row["skill"] else 0
            targets.append(run)
        for target in targets:
            for field in FIELDS:
                target[field] += row[field]
        daily[str(row["day"]), skill] += row["cost"]
        last_used[skill] = max(last_used.get(skill, row["last_ts"]), row["last_ts"])

    out = []
    for skill, values in skills.items():
        split = [dict(id=c, name=names[c], **v) for (s, c), v in per_computer.items() if s == skill]
        out.append(dict(skill=skill, slot=slot.get(skill), share=values["cost"] / total["cost"] if total["cost"] else 0,
                        last_used=last_used[skill].isoformat(), computers=sorted(split, key=lambda c: -c["cost"]), **values))
    runs = sorted(run_rows.values(), key=lambda r: r["started"], reverse=True)[:100]
    for run in runs:
        run["models"] = sorted(run["models"])
    return dict(
        total=total, skills=sorted(out, key=lambda s: -s["cost"]), runs=runs,
        daily=[dict(day=d, skill=s, cost=c) for (d, s), c in sorted(daily.items(), key=lambda x: (x[0][0], x[0][1] or ""))],
        since=since.astimezone(zone).date().isoformat() if since else None, today=now.astimezone(zone).date().isoformat(),
        sessions=[r["title"] for r in db.execute("select distinct title from sessions where title is not null and scheduled_task is null order by 1")],
        unpriced=sorted(unpriced), **status(db))


def status(db):
    rows = db.execute("select id, name, kind, created_at, last_seen, revoked from computers order by name").fetchall()
    seen = [r["last_seen"] for r in rows if r["last_seen"]]
    return dict(computers=[{**r, "created_at": r["created_at"].isoformat(), "last_seen": r["last_seen"] and r["last_seen"].isoformat()} for r in rows],
                updated=max(seen).isoformat() if seen else None)
