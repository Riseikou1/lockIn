"""Create a confirmed email/password account in the local Supabase Auth service."""
import argparse
from getpass import getpass
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email", help="email for the new local test account")
    args = parser.parse_args()
    env_path = ROOT / ".env"
    if not env_path.is_file():
        parser.error("create the root .env using scripts/local-setup.py first")
    values = dict(line.strip().split("=", 1) for line in env_path.read_text().splitlines()
                  if "=" in line and not line.lstrip().startswith("#"))
    url = values.get("SUPABASE_URL") or values.get("NEXT_PUBLIC_SUPABASE_URL", "")
    key = values.get("SUPABASE_STORAGE_KEY", "")
    if urlsplit(url).hostname not in {"localhost", "127.0.0.1", "::1"} or not key:
        parser.error("a local Supabase URL and a local server key are required")
    password = getpass("Local password (at least 12 characters): ")
    if len(password) < 12 or password != getpass("Confirm local password: "):
        parser.error("the passwords must match and contain at least 12 characters")
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    request = Request(f"{url.rstrip('/')}/auth/v1/admin/users", method="POST", headers=headers,
                      data=json.dumps({"email": args.email, "password": password, "email_confirm": True}).encode())
    try:
        with urlopen(request, timeout=10):
            print("Created the local account. Sign in with its email and password.")
    except HTTPError as error:
        parser.error(f"Supabase Auth rejected the account ({error.code}); check the email and whether it already exists")
    except (OSError, URLError):
        parser.error("the local Auth service could not be reached")


if __name__ == "__main__":
    main()
