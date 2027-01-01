# LockIn

LockIn is a private university study workspace. Organize materials into nested folders, open an original document beside its explanations, and use cited AI tutoring, notes, quizzes, and flashcards to study. Review mistakes and build an exam plan from the topics you have practiced.

- [Product roadmap and competition context](docs/README.md)
- [Architecture and API contracts](docs/architecture.md)
- [Auth, Supabase, and deployment checklist](docs/deployment.md)
- [Milestone 3 engineering report](docs/milestones/M03-report.md)
- [Milestone 4 implementation and verification report](docs/milestones/M04-report.md)

## Run locally

Install Node.js **22.23.3**, Python **3.13.15**, [uv](https://docs.astral.sh/uv/) **0.12.20**, a Docker-compatible runtime or the experimental Supabase CLI native runtime, and the `psql` client. Run these commands from the repository root.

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

The parser has a separate locked Python 3.12 environment for Linux x86-64 and CPU-only PyTorch. On Debian or Ubuntu install `libseccomp2`, `tesseract-ocr`, `tesseract-ocr-eng`, and `tesseract-ocr-kor`. Install `fonts-noto-cjk` to generate the Korean test fixture.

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

## Study from My Library

- **Home** accepts multiple files and lets you choose or create their destination folder. Browse and search from **My Library**. Use **Create subfolder** and **Edit folder** to organize the tree. Moving files preserves their original uploads, processing revisions, and links. Folder Trash supports restoring a folder with its contents.
- **Materials** shows processing and file controls. Open a processed document to access notes, a quiz, flashcards, AI Tutor, and **Explanations**. Generate by page, slide, or section. Select a single unit to regenerate it and export a generated PDF study document from a PDF original.
- **AI Tutor** shows searchable excerpts and cited conversations. Use **Save to notebook** on a grounded answer to keep its citation references.
- **Notebook** supports rich text, checklists, tables, code, inline and block equations, private course attachments, search, and Markdown export. Changes autosave. A failed save keeps a recovery draft in the same browser tab. A revision conflict lets you save your edits as a copy or reopen the server version.
- **Practice** holds saved quizzes and flashcard decks. Resume unfinished attempts, inspect explanations after submission, and review cards when due.
- **Mistakes** shows incorrect and partially correct submitted answers with explanations and citations. **Study Progress** shows first-attempt objective results alongside repeated practice and flashcard confidence. Create a study plan with selected folders, an exam date, and daily time. Edit, accept, reject, or complete its tasks.

When using OpenAI, generation and semantic grading use the consent switch in AI Tutor. **AI activity** tracks learning-generation requests and opens editable note drafts. Page explanations use the document worker and retain progress across restarts. The header language selector persists the English or Korean interface preference. Settings stores a separate default output language for new study materials.

## Verify

```bash
npm run lint
npm run typecheck
npm run build
npm audit --audit-level=low
uv run --directory apps/api --locked pytest -q -m 'not integration and not parser_fixture and not live_provider'
uv run --directory apps/api --locked pip-audit --local --strict
```

With the disposable local Supabase stack, parser and root `.env` in place, run the mandatory suite. Worker configuration comes from `WorkerSettings`, including values written by `scripts/local-setup.py`. The test guard fails CI if any mandatory test skips. The synthetic live OpenAI smoke remains opt-in.

```bash
RUN_SUPABASE_INTEGRATION=1 uv run --directory apps/api --locked pytest -qrs --require-mandatory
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

With Supabase CLI 3.8.0, the native runtime provides a real disposable stack on Linux without a Docker daemon. To use it, set `SUPABASE_EXPERIMENTAL_STACK_ENABLED=1`, run `npx --yes supabase@3.8.0 stack start --runtime native --eager --exclude functions,realtime,studio,mail,analytics,pooler` in place of the Docker start command, then run the same local setup script.

Read the [architecture](docs/architecture.md) for the extractive grounding policy and the [deployment checklist](docs/deployment.md#cpu-worker-deployment) for worker container and audit details.

### Stabilization results

The disposable Supabase CLI native stack passed all 84 mandatory backend tests and both production Chromium flows. The only skip was `test_live_openai_synthetic_smoke`, which requires authorization for paid calls. The local Supabase security advisor reported no warning-level or higher issues. The production Webpack build, lint, typecheck, and workflow lint passed.

| Deterministic evaluation | Retrieval recall@6 | Correct answers or dispositions | Valid citations | Correct abstentions |
| --- | --- | --- | --- | --- |
| Original suite, Milestone 2 | 8/8 | 8/8 answerable | 8/8 | 4/4 |
| Original suite, stabilized | 8/8 | 8/8 answerable | 8/8 | 4/4 |
| Scripted challenge suite | 15/15 expected source hits | 14/14 cases | 7/7 | 7/7 |

The challenge suite blocked six drafts the old ID-and-quote check would have published. It averaged 6.00 ms for retrieval, 1.46 ms for scripted generation, and 60 µs for grounding. The original suite averaged 7.25 ms for text parsing, 4.13 ms for indexing, and 13.67 ms end to end per turn in this local run. These are synthetic fixture measurements. The challenge provider used an estimated 4,487 input units and 199 output units across its scripted responses.

To repeat the multi-page CPU benchmark with generated lecture documents and the same parser settings:

```bash
uv run --directory apps/parser --locked python benchmark.py /absolute/path/to/docling-models
```

In a serial before/after run, the 10-page PDF with tables took 35.68 s before and 32.87 s after. The 20-slide PowerPoint with a repeated raster figure took 3.98 s before and 2.97 s after. Both versions recovered all page and slide locators, 70 blocks, and 10 tables per file. The parser now reuses OCR for identical embedded pictures within a document. The timings are single-run observations on the local CPU.
