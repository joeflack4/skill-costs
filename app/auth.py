"""Password login, signed cookies and computer tokens. Only hashes are stored."""
import base64, hashlib, hmac, secrets, sys, time

COOKIE = "skill_costs_session"
COOKIE_SECONDS = 30 * 24 * 3600


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, key = stored.strip().split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(got, base64.b64decode(key))
    except ValueError:
        return False


def _sign(value: str, key: str) -> str:
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def make_cookie(key: str, now=None) -> str:
    expires = str(int((now or time.time()) + COOKIE_SECONDS))
    return f"{expires}.{_sign(expires, key)}"


def valid_cookie(cookie, key: str) -> bool:
    expires, _, signature = (cookie or "").partition(".")
    return (expires.isascii() and expires.isdigit() and signature.isascii()
            and hmac.compare_digest(signature, _sign(expires, key)) and int(expires) > time.time())


def new_token(computer_id: str):
    """Return (token, hash). The computer's stable ID is part of its token."""
    token = f"sc_{computer_id}_{secrets.token_urlsafe(32)}"
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Attempts:
    """At most `limit` failed logins per address in `window` seconds. Cloud Run runs one copy, so memory is enough."""

    def __init__(self, limit=5, window=900):
        self.limit, self.window, self.failed = limit, window, {}

    def blocked(self, who):
        now = time.time()
        self.failed = {k: t for k, v in self.failed.items() if (t := [x for x in v if x > now - self.window])}
        return len(self.failed.get(who, [])) >= self.limit

    def fail(self, who):
        self.failed.setdefault(who, []).append(time.time())


if __name__ == "__main__":  # `python -m app.auth < password-file` prints the hash for Secret Manager
    sys.stdout.write(hash_password(sys.stdin.readline().rstrip("\r\n")))
