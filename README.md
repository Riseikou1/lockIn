# LockIn

LockIn is an original university study workspace. Create a private course, upload materials, search extracted text, and ask a course tutor for answers with verifiable excerpts from the originals.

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

The Supabase CLI applies the versioned migrations when it starts a new local database. For a previously started stack, apply pending migrations with `npx --yes supabase@3.8.0 migration up`. The setup script gives the local API and worker roles separate random passwords and writes one root `.env` with restricted permissions. Both apps and the local user script read it. For manual setup, copy the root [`.env.example`](.env.example) to `.env` and fill in your values.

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

## Start the document worker

The parser has a separate locked Python 3.12 environment for Linux x86-64 and CPU-only PyTorch. On Debian or Ubuntu install `tesseract-ocr`, `tesseract-ocr-eng`, and `tesseract-ocr-kor`. Install `fonts-noto-cjk` to generate the Korean test fixture.

```bash
uv sync --directory apps/parser --python 3.12 --locked
uv run --directory apps/parser --locked docling-tools models download layout tableformer -o /absolute/path/to/docling-models
```

Set `KNOWLEDGE_MODEL_CACHE` to that path in the root environment. Set `KNOWLEDGE_PROVIDER=offline` for deterministic local demo answers, or leave it at `disabled` to use text extraction and search alone. To use the real tutor, set `KNOWLEDGE_PROVIDER=openai` and a server-only `OPENAI_API_KEY` for both API and worker. Enable OpenAI inside the course before uploading or reprocessing. Restart the affected processes after environment edits.

```bash
uv run --directory apps/api --locked python -m ai_buddy.knowledge.worker
```

In the course, upload a file and follow its status. Open **Preview** or search under **Sources**. In **AI Tutor**, start a conversation, select its sources, and ask a question. Open a citation to read the supporting text and download the original. For uploads that predate the queue migration, use **Process file** or run a bounded backfill.

```bash
uv run --directory apps/api --locked python -m ai_buddy.knowledge.worker --backfill 100
```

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

Keep FastAPI and the document worker running in offline mode, stop the Next.js dev server, and run the browser tests against the production build. Playwright starts Next.js and creates temporary local Auth users for the desktop and mobile tests.

```bash
npx playwright install chromium
npm run build
RUN_KNOWLEDGE_BROWSER=1 npm run test:browser
```

Use `npx playwright install --with-deps chromium` on Linux if browser system libraries are missing. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use an installed Chromium-compatible browser. GitHub Actions runs the same checks with a disposable Supabase CLI stack.

## Upload recovery

The default file limit is 25 MiB. Supported extensions are `.pdf`, `.pptx`, `.docx`, `.txt`, `.md`, `.png`, `.jpg`, `.jpeg`, and `.webp`. Rename files while keeping their extension. When an upload is interrupted, choose the original file to retry from its pending entry, or delete that entry. A failed deletion remains visible as pending cleanup. Retry the deletion to finish it.

The API includes a bounded-scope cleanup command for the delayed Storage recheck. Run it daily if operating a persistent environment. See [the cleanup procedure](docs/deployment.md#storage-reconciliation).

## Knowledge Engine checks

```bash
RUN_DOCLING_FIXTURES=1 uv run --directory apps/api --locked pytest -qs tests/test_parser_fixtures.py
RUN_SUPABASE_INTEGRATION=1 uv run --directory apps/api --locked pytest -qs tests/test_knowledge_integration.py
```

These checks measure the locked CPU parser and the deterministic offline tutor against synthetic material. The offline tutor is an extractive fixture implementation. See [the release checklist](docs/deployment.md#knowledge-engine) for hosted and opt-in live-provider verification.

The milestone verification used disposable local PostgreSQL 17 with pgvector, Supabase Auth, Storage, and PostgREST. It passed 64 backend tests and both Chromium viewport flows. The deterministic 12-question evaluation scored 8/8 retrieval recall at 6, 8/8 valid citations, and 4/4 abstentions on unsupported questions. The real single-page CPU fixtures took 8.9–10.1 seconds for PDF, 2.8–3.1 seconds for Office, and 0.34–0.35 seconds for standalone OCR. The live OpenAI smoke test is opt-in.
