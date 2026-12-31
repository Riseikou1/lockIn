"""Configure app env files for an already running, disposable Supabase CLI stack."""
import argparse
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
    parser.add_argument("--refresh", action="store_true", help="Replace the existing local application env files")
    parser.add_argument("--api-port", default=8000, type=int)
    args = parser.parse_args()
    if not 1 <= args.api_port <= 65535:
        parser.error("choose an API port between 1 and 65535")
    api_env = ROOT / "apps/api/.env"
    web_env = ROOT / "apps/web/.env.local"
    if not args.refresh and (api_env.exists() or web_env.exists()):
        parser.error("local env files already exist; use --refresh to replace them")

    status = subprocess.run([*CLI, "status", "-o", "json"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    if status.returncode:
        parser.error("could not read local Supabase status; check that the stack is running")
    try:
        values = json.loads(status.stdout)
    except json.JSONDecodeError:
        parser.error("the Supabase CLI returned invalid JSON status")
    if not isinstance(values, dict):
        parser.error("the Supabase CLI returned an unexpected JSON status")

    supabase = values.get("API_URL", "")
    db_url = values.get("DB_URL", "")
    public_key = values.get("ANON_KEY") or values.get("PUBLISHABLE_KEY")
    storage_key = values.get("SERVICE_ROLE_KEY") or values.get("SECRET_KEY")
    db = urlsplit(db_url)
    if (urlsplit(supabase).hostname not in {"127.0.0.1", "localhost"} or db.hostname not in {"127.0.0.1", "localhost"}
            or not public_key or not storage_key or not db.port):
        parser.error("the CLI did not report local API, database, and Auth keys")

    password = secrets.token_urlsafe(32)
    applied = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", db_url], cwd=ROOT, text=True,
                             input=f"alter role ai_buddy_api with login password '{password}';\n", capture_output=True)
    if applied.returncode:
        parser.error("could not configure ai_buddy_api; check psql and confirm the foundation migration was applied")
    database = urlunsplit((db.scheme, f"ai_buddy_api:{password}@{db.hostname}:{db.port}", db.path, db.query, ""))
    origin = "http://127.0.0.1:3000"
    environments = {
        api_env: {"SUPABASE_URL": supabase, "SUPABASE_PUBLIC_KEY": public_key, "SUPABASE_STORAGE_KEY": storage_key,
                  "DATABASE_URL": database, "ALLOWED_ORIGINS": json.dumps([origin]), "MAX_UPLOAD_BYTES": "26214400"},
        web_env: {"NEXT_PUBLIC_SUPABASE_URL": supabase, "NEXT_PUBLIC_SUPABASE_KEY": public_key,
                  "NEXT_PUBLIC_API_URL": f"http://127.0.0.1:{args.api_port}", "NEXT_PUBLIC_SITE_URL": origin,
                  "NEXT_PUBLIC_LOCAL_EMAIL_AUTH": "true"},
    }
    for path, fields in environments.items():
        flags = os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | (os.O_TRUNC if args.refresh else os.O_EXCL)
        with os.fdopen(os.open(path, flags, 0o600), "w") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write("".join(f"{key}={value}\n" for key, value in fields.items()))
    print("Wrote the local API and web environment files.")


if __name__ == "__main__":
    main()
