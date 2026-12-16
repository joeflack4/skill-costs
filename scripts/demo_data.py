"""Fill an empty LOCAL database with made-up usage, to try the dashboard or take screenshots.

Usage: DATABASE_URL=postgresql://...@localhost/... python scripts/demo_data.py
"""
import os, random, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent.parent))
from app import auth, ingest
from app.main import Store

SKILLS = [("review-code", 9), ("daily-plan", 8), ("write-tests", 6), ("release-notes", 5), ("tidy-inbox", 4), ("meeting-notes", 3),
          ("draft-post", 3), ("fix-links", 2), ("spell-check", 0.4), ("make-icons", 0.3), ("rename-files", 0.2)]


def main():
    url = os.environ["DATABASE_URL"]
    if urlsplit(url).hostname not in ("localhost", "127.0.0.1"):
        sys.exit("Only for a local database.")
    pick, now, n = random.Random(7), datetime.now(timezone.utc), 0
    with Store(url).connect() as db:
        if db.execute("select 1 from computers").fetchone():
            sys.exit("This database already has data.")
        for computer, name in (("demo-a", "Laptop"), ("demo-b", "Desktop")):
            db.execute("insert into computers (id, name, token_hash, last_seen) values (%s, %s, %s, now())", (computer, name, auth.new_token(computer)[1]))
            for day in range(30):
                start = (now - timedelta(days=day)).replace(hour=14, minute=0)
                if start > now:
                    start = now - timedelta(minutes=30)
                for number in range(pick.randint(1, 4)):
                    session, planned = f"demo-{computer}-{day}-{number}", number == 0 and computer == "demo-a"
                    rows = []
                    for step in range(pick.randint(3, 9)):
                        n += 1
                        skill = "daily-plan" if planned else pick.choices([s for s, _ in SKILLS] + [None], [w for _, w in SKILLS] + [14])[0]
                        if step == 0:
                            skill = None
                        rows.append(dict(message_id=f"demo-{n}", session_id=session, ts=(start + timedelta(minutes=step)).isoformat(),
                                         model=pick.choice(["claude-opus-5-5", "claude-sonnet-5-5"]), label_source="claude_code" if skill else "none",
                                         skill=f"{skill}:{skill}" if skill and computer == "demo-b" else skill, input_tokens=pick.randint(2, 300),
                                         cache_write_1h=pick.randint(20_000, 70_000) if step == 0 else pick.randint(500, 9000),
                                         cache_read=step * pick.randint(30_000, 90_000), output_tokens=pick.randint(100, 6000)))
                    ingest.store(db, computer, *ingest.parse({"requests": rows, "sessions": [dict(
                        session_id=session, started_at=start.isoformat(), scheduled_task="morning-plan" if planned else None,
                        title="morning-plan" if planned else pick.choice([None, "website-orchestrator"]))]}))
    print(f"Added {n} made-up requests.")


if __name__ == "__main__":
    main()
