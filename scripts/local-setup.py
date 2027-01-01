"""Configure the root .env for an already running, disposable Supabase CLI stack."""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
CLI = ["npx", "--yes", "supabase@3.8.0"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Replace the existing root .env")
    parser.add_argument("--api-port", default=8000, type=int)
    args = parser.parse_args()
    if not 1 <= args.api_port <= 65535:
        parser.error("choose an API port between 1 and 65535")
    env_path = ROOT / ".env"
    if not args.refresh and env_path.exists():
        parser.error("root .env already exists; use --refresh to replace it")

    status = subprocess.run([*CLI, "status", "--output-format", "json"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    if status.returncode:
        parser.error("could not read local Supabase status; check that the stack is running")
    try:
        values = json.loads(status.stdout)
    except json.JSONDecodeError:
        parser.error("the Supabase CLI returned invalid JSON status")
    if not isinstance(values, dict):
        parser.error("the Supabase CLI returned an unexpected JSON status")

    if isinstance(values.get("env"), dict):
        values = values["env"]

    supabase = values.get("API_URL", "")
    db_url = values.get("DB_URL", "")
    public_key = values.get("ANON_KEY") or values.get("PUBLISHABLE_KEY")
    storage_key = values.get("SERVICE_ROLE_KEY") or values.get("SECRET_KEY")
    db = urlsplit(db_url)
    if (urlsplit(supabase).hostname not in {"127.0.0.1", "localhost"} or db.hostname not in {"127.0.0.1", "localhost"}
            or not public_key or not storage_key or not db.port):
        parser.error("the CLI did not report local API, database, and Auth keys")

    existing = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            name, marker, value = line.partition("=")
            if marker and name in {"BYOK_ENCRYPTION_KEY", "BYOK_KEY_VERSION", "BYOK_PREVIOUS_KEYS"}:
                existing[name] = value

    password = secrets.token_urlsafe(32)
    applied = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", db_url], cwd=ROOT, text=True,
                             input=f"alter role ai_buddy_api with login password '{password}';\n",
                             capture_output=True)
    if applied.returncode:
        parser.error("could not configure the API database role; check psql and apply the repository migrations")
    database = urlunsplit((db.scheme, f"ai_buddy_api:{password}@{db.hostname}:{db.port}", db.path, db.query, ""))
    origin = "http://127.0.0.1:3000"
    environment = {
        "NEXT_PUBLIC_SUPABASE_URL": supabase,
        "NEXT_PUBLIC_SUPABASE_KEY": public_key,
        "NEXT_PUBLIC_API_URL": f"http://127.0.0.1:{args.api_port}",
        "NEXT_PUBLIC_SITE_URL": origin,
        "NEXT_PUBLIC_LOCAL_EMAIL_AUTH": "true",
        "SUPABASE_STORAGE_KEY": storage_key,
        "DATABASE_URL": database,
        "BYOK_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "ALLOWED_ORIGINS": json.dumps([origin]),
        "MAX_UPLOAD_BYTES": "26214400",
    }
    environment.update({name: value for name, value in existing.items() if value})
    flags = os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | (os.O_TRUNC if args.refresh else os.O_EXCL)
    with os.fdopen(os.open(env_path, flags, 0o600), "w") as output:
        os.fchmod(output.fileno(), 0o600)
        output.write("".join(f"{key}={value}\n" for key, value in environment.items()))
    print("Wrote the root .env.")


if __name__ == "__main__":
    main()
