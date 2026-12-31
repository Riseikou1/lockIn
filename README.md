# AI Buddy

AI Buddy is an original university study workspace. Milestone 1 provides private, persistent course workspaces and file libraries. Sign in, create a course, and upload, rename, download, or delete its materials.

- [Product roadmap and competition context](docs/README.md)
- [Architecture and API contracts](docs/architecture.md)
- [Auth, Supabase, and deployment checklist](docs/deployment.md)

## Run locally

Install Node.js **22.23.3**, Python **3.13.15**, [uv](https://docs.astral.sh/uv/) **0.12.20**, Docker with daemon access, and the `psql` client. Run these commands from the repository root.

```bash
npm ci
uv sync --directory apps/api --locked
npx --yes supabase@3.8.0 start
python3 scripts/local-setup.py
python3 scripts/local-user.py student@example.com
```

The Supabase CLI applies the versioned migration when it starts a new local database. For a previously started stack, apply pending migrations with `npx --yes supabase@3.8.0 migration up`. The setup script gives the local `ai_buddy_api` role a random password and writes one root `.env` with restricted permissions. Both apps and the local user script read it. For manual setup, copy the root [`.env.example`](.env.example) to `.env` and fill in your values.

If you previously set up separate app env files, run `python3 scripts/local-setup.py` to generate the root file, carry over any custom values, and remove the old app files after checking the new configuration.

Run the API and web app in separate terminals.

```bash
uv run --directory apps/api --locked uvicorn ai_buddy.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

```bash
npm run dev
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000), select **Sign in**, and use the local email account. Use the same loopback hostname throughout so cookies and redirect URLs match. If API port 8000 is taken, set `NEXT_PUBLIC_API_URL=http://127.0.0.1:8100` in the root `.env` and start Uvicorn on port 8100. Use `python3 scripts/local-setup.py --refresh` if you need to regenerate the root file and rotate the local DB role password.

Local Google and Kakao providers are disabled by default. The [deployment checklist](docs/deployment.md) lists exact provider and app callbacks for local and hosted configurations.

## Verify

```bash
npm run lint
npm run typecheck
npm run build
npm audit --audit-level=low
uv run --directory apps/api --locked pytest -q -m 'not integration'
uv run --directory apps/api --locked pip-audit --local --strict
```

With the disposable local Supabase stack and root `.env` in place, run the real integration tests.

```bash
RUN_SUPABASE_INTEGRATION=1 uv run --directory apps/api --locked pytest -q -m integration
```

Keep FastAPI running, stop the Next.js dev server, and run the browser tests against the production build. Playwright starts Next.js and creates temporary local Auth users for the desktop and mobile tests.

```bash
npx playwright install chromium
npm run build
npm run test:browser
```

Use `npx playwright install --with-deps chromium` on Linux if browser system libraries are missing. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use an installed Chromium-compatible browser. GitHub Actions runs the same checks with a disposable Supabase CLI stack.

## Upload recovery

The default file limit is 25 MiB. Supported extensions are `.pdf`, `.pptx`, `.docx`, `.txt`, `.md`, `.png`, `.jpg`, `.jpeg`, and `.webp`. Rename files while keeping their extension. When an upload is interrupted, choose the original file to retry from its pending entry, or delete that entry. A failed deletion remains visible as pending cleanup. Retry the deletion to finish it.

The API includes a bounded-scope cleanup command for the delayed Storage recheck. Run it daily if operating a persistent environment. See [the cleanup procedure](docs/deployment.md#storage-reconciliation).

## Verification status

The API integration tests and both browser smoke tests ran against real local PostgreSQL, Supabase Auth, PostgREST, and Storage. This workstation denied access to the Docker daemon, so the services ran as standalone processes behind a loopback gateway. The standard CLI/Docker path, hosted deployment, and live Google and Kakao sign-in remain unverified here. The local Supabase security advisor reported no findings at warning severity or above. Provider credentials were unavailable. No project was pushed or deployed.
