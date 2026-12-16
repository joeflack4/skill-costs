import os, sys
from pathlib import Path
import psycopg, pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "collector")]
from app import auth
from app.main import create_app

URL = os.environ.get("TEST_DATABASE_URL", "")
PASSWORD = "made-up-test-password"
HASH = auth.hash_password(PASSWORD)


@pytest.fixture
def app():
    if "test" not in URL:
        assert not os.environ.get("REQUIRE_DATABASE"), "the database tests must not be skipped here"
        pytest.skip("set TEST_DATABASE_URL to a throwaway database with 'test' in its name")
    with psycopg.connect(URL, autocommit=True) as db:
        db.execute("drop schema public cascade; create schema public")
    return create_app(URL, HASH, "k" * 40, secure=False)


@pytest.fixture
def visitor(app):
    return TestClient(app, base_url="http://localhost", follow_redirects=False)


class Browser:
    def __init__(self, app):
        self.http = TestClient(app, base_url="http://localhost", follow_redirects=False, headers={"Origin": "http://localhost"})
        assert self.http.post("/login", data={"password": PASSWORD}).status_code == 303

    def change(self, action, **body):
        return self.http.post("/api/settings", json={"action": action, **body})

    def add(self, name, kind="collector"):
        return self.change("add_computer", name=name, kind=kind).json()

    def usage(self, **query):
        answer = self.http.get("/api/usage", params={"days": 0, **query})
        assert answer.status_code == 200, answer.text
        return answer.json()


@pytest.fixture
def browser(app):
    return Browser(app)


def send(http, token, sessions=(), requests=(), path="/api/ingest"):
    return http.post(path, json={"sessions": list(sessions), "requests": list(requests)}, headers={"Authorization": f"Bearer {token}"})


def session(session_id, **more):
    return {"session_id": session_id, "title": None, "scheduled_task": None, "started_at": "2030-01-05T10:00:00Z", "claude_total": None, **more}


def request(message_id, session_id, skill=None, output=100_000, **more):
    """By default, 100,000 output tokens on Opus 5.5: exactly $2.00."""
    return {"message_id": message_id, "session_id": session_id, "agent_id": None, "ts": "2030-01-05T10:00:00Z", "model": "claude-opus-5-5",
            "skill": skill, "label_source": "claude_code" if skill else "none", "output_tokens": output, **more}
