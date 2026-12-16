#!/usr/bin/env python3
"""Put the dashboard's three secrets into Google Secret Manager. Run it on a computer signed in to gcloud.

  python3 scripts/set_secrets.py --project YOUR_PROJECT

It asks for the database's connection string and makes a strong random dashboard password. On a Mac, both can live in
Keychain: the connection string is read from the item `skill-costs-neon-url` if there is one, and the password is saved as
`skill-costs-dashboard-password`. Elsewhere the password is shown once, so that you can put it in a password manager.
Google gets only a hash of the password. Secrets travel through standard input, so they never show in the process list.
"""
import argparse, getpass, re, secrets, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.auth import hash_password

MAC = sys.platform == "darwin"


def keychain_read(service):
    if not MAC:
        return None
    done = subprocess.run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def keychain_save(service, value):
    command = f'add-generic-password -U -s "{service}" -a "{getpass.getuser()}" -w "{value}"\n'
    subprocess.run(["security", "-i"], input=command, text=True, capture_output=True)
    if keychain_read(service) != value:
        sys.exit("Could not save the password in Keychain.")


def put(project, name, value):
    done = subprocess.run(["gcloud", "secrets", "versions", "add", name, "--project", project, "--data-file=-"], input=value, text=True, capture_output=True)
    if done.returncode:
        sys.exit(f"Could not save {name}: {done.stderr.strip()}")
    print("Saved", name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--new-password", action="store_true", help="replace only the dashboard password; also logs out every browser")
    args = parser.parse_args()
    if not args.new_password:
        url = keychain_read("skill-costs-neon-url") or getpass.getpass("Database connection string (it stays hidden): ").strip()
        if not re.match(r"postgres(ql)?://\S+$", url):
            sys.exit("That doesn't look like a Postgres connection string.")
        put(args.project, "skill-costs-database-url", url)
    password = None if args.new_password else keychain_read("skill-costs-dashboard-password")
    if not password:
        password = secrets.token_urlsafe(24)
        if MAC:
            keychain_save("skill-costs-dashboard-password", password)
            print("Dashboard password saved in Keychain as skill-costs-dashboard-password")
        else:
            print("Dashboard password, shown only once. Save it in your password manager:", password)
    put(args.project, "skill-costs-password-hash", hash_password(password))
    put(args.project, "skill-costs-session-key", secrets.token_urlsafe(48))


if __name__ == "__main__":
    main()
