# Supabase, OAuth, and deployment checklist

Use a dedicated LockIn Supabase project and deployment. The product code and CSS artwork are original to this workspace. DM Sans and Instrument Serif ship from Fontsource under the SIL Open Font License. Preserve dependency license notices when redistributing packages. The [shadcn/ui MIT notice](shadcn-license.txt) covers the adapted Button. The lockfiles record third-party dependency versions.

## Supabase and OAuth

1. Create a Supabase project with Auth, the Data API, and Storage enabled. Apply all versioned migrations in `supabase/migrations` through the Supabase CLI or your approved migration pipeline. Keep `ai_buddy_private` outside exposed Data API schemas. Verify that `course-materials` is private and that its storage limit can accommodate `MAX_UPLOAD_BYTES`.
2. Connect using a privileged PostgreSQL administration session and run `\password ai_buddy_api` and `\password ai_buddy_worker` in `psql`. Use a generated password kept in your secret store. Give FastAPI only its API role connection URL with `sslmode=require` for a hosted connection. With a Supabase session pooler, use its required `ai_buddy_api.<project-ref>` username. Give the worker only its worker role connection URL. Set the storage key and publishable key separately.
3. In Supabase Auth URL Configuration, set the **Site URL** to the exact deployed frontend origin. Add the exact `/auth/callback` URL to **Redirect URLs**. Each allowed preview origin needs its own frontend environment settings and redirect entry. Avoid wildcard redirects for production. The app callback always returns to `/workspace` on the configured origin.
4. In Google Cloud, configure the OAuth consent screen, add the app origin to **Authorized JavaScript origins**, and create a **Web application** OAuth client. Use the Supabase callback as an **Authorized redirect URI**. Enter the client ID and client secret only under the Google provider in Supabase Auth. [Google provider setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-google)
5. In Kakao Developers, register the web platform and activate Kakao Login. Add the Supabase callback as a **Redirect URI**. Enable the nickname scope and use the REST API Key as the Supabase client ID. Generate a Kakao client secret and set the matching secret in Supabase. For apps without access to Kakao email consent, enable **Allow users without an email** in Supabase; the app supports accounts without an email. [Kakao provider setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-kakao)
6. For local OAuth, enable the providers in `supabase/config.jsonc` and reference untracked variables with `env(AI_BUDDY_GOOGLE_ID)`, `env(AI_BUDDY_GOOGLE_SECRET)`, `env(AI_BUDDY_KAKAO_ID)`, and `env(AI_BUDDY_KAKAO_SECRET)`. Put those names in `client_id` and `secret` for their respective providers. Set Kakao `email_optional` when using nickname only. Restart the local stack after editing Auth provider settings. Use the local email path when working without provider credentials. [Supabase Auth configuration](https://supabase.com/docs/guides/local-development/cli/config)

| Setting | Local | Hosted pattern |
| --- | --- | --- |
| Google and Kakao registered **provider callback** | `http://127.0.0.1:54321/auth/v1/callback` | `https://<project-ref>.supabase.co/auth/v1/callback` |
| Supabase **Site URL** | `http://127.0.0.1:3000` | `https://<web-host>` |
| Supabase **Redirect URLs**, app PKCE callback | `http://127.0.0.1:3000/auth/callback` | `https://<web-host>/auth/callback` |

## Application deployment

- **FastAPI**. Build the supplied container with `docker build -t ai-buddy-api apps/api`. Supply the server-only variables listed in the root [`.env.example`](../.env.example) through the host secret manager, along with the Supabase URL and public key as `SUPABASE_URL` and `SUPABASE_PUBLIC_KEY`. The container listens on port 8000. Configure external TLS, a load balancer request size at or above `MAX_UPLOAD_BYTES`, and timeouts long enough for uploads and Storage cleanup. Use `/readyz` for readiness and `/healthz` for liveness. Keep `ALLOWED_ORIGINS` limited to the deployed HTTPS web origins. Use a dedicated low-cost API host that accepts large request bodies. The web app sends bytes directly to FastAPI and avoids hosting-provider limits on Next.js route bodies.
- **Next.js**. Set the Vercel root directory to `apps/web`, include workspace files outside the root, and use Node.js 22 with the checked-in npm lockfile. Set `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_KEY`, `NEXT_PUBLIC_API_URL`, and `NEXT_PUBLIC_SITE_URL` before building. Leave `NEXT_PUBLIC_LOCAL_EMAIL_AUTH` off in hosted environments. Configure Supabase to disable email login or require confirmation according to your production account policy. [Vercel monorepo configuration](https://vercel.com/docs/monorepos)
- **Release verification**. Verify `/readyz`, private download behavior and cross-account isolation in the target environment. Test each configured OAuth provider through its full consent and callback flow, and confirm cookie restoration and logout. The checked-in tests use local email sign-in. Live providers, hosted gateway behavior, and Vercel deployment have not been verified.

## Storage reconciliation

Schedule this single command daily using the API's environment. It checks due deletion keys, repeats the Storage API removal, and clears only keys whose removal succeeds. A nonzero exit should trigger a later retry. The cleanup addresses remain in PostgreSQL until the command succeeds.

```bash
uv run --directory apps/api --locked python -m ai_buddy.maintenance
```

With the API container image, run `python -m ai_buddy.maintenance` as a one-off command. For a visible `Cleanup pending` course or file, finish the original deletion using **Retry course deletion** or the file's retry action. The maintenance command rechecks completed deletions and does not change user-visible lifecycle states.

## Knowledge Engine

1. Run FastAPI on the existing API image. Start the worker separately from the repository root with `uv run --directory apps/api --locked python -m ai_buddy.knowledge.worker`. The worker host needs the locked Linux x86-64 Python 3.12 environment next to the API checkout, or absolute `KNOWLEDGE_PARSER_PYTHON` and `KNOWLEDGE_PARSER_SCRIPT` paths. Use a dedicated OS user, a private temporary volume with a filesystem quota, memory and CPU limits, and one worker per CPU slot. A custom `KNOWLEDGE_SCRATCH_DIR` must be owned by the worker and have mode `0700`. Startup removes a bounded batch of abandoned job directories older than one hour. Start with about 2 GiB for installed packages and model storage and 4 GiB available for parsing.
2. Set `WORKER_DATABASE_URL` using the `ai_buddy_worker` role and TLS for hosted PostgreSQL. Supply the server-only `WORKER_STORAGE_KEY` or the existing Storage secret for that process. Keep the worker and API database credentials separate. The worker streams the exact key returned by the lease-verified database lookup then checks length and SHA-256. Keep the worker private and limit outbound access to PostgreSQL, Supabase Storage, and the selected provider. The parser denies network syscalls with libseccomp2, including for Tesseract child processes. Mount its models read-only.
3. Install libseccomp2, Tesseract, and the `eng` and `kor` traineddata packages. Confirm both with `tesseract --list-langs`. Set `TESSDATA_PREFIX` for a custom traineddata location. Prefetch the Docling models using the README command, keep a release snapshot, and set `KNOWLEDGE_MODEL_CACHE`. Preserve license notices for the packages and fetched model artifacts. Docling is MIT, the Heron layout is Apache-2.0, the TableFormer v2.3.0 model snapshot declares CDLA-Permissive-2.0, PyTorch is BSD-style, and Tesseract and its language data are Apache-2.0. [Docling](https://github.com/docling-project/docling) [Heron](https://huggingface.co/docling-project/docling-layout-heron) [TableFormer](https://huggingface.co/docling-project/docling-models/tree/v2.3.0) [Tesseract traineddata](https://github.com/tesseract-ocr/tessdata)
4. Set `KNOWLEDGE_PROVIDER=disabled` for local text preview and lexical search, `offline` for deterministic demos, or `openai` with a server-only key and matching API and worker embedding configuration. Per-course consent is required before the worker or tutor sends data to OpenAI. `KNOWLEDGE_PARSE_ONLY=true` keeps new worker extraction local. Changing provider, embedding model, or parser options requires explicit reprocessing. Coordinate worker and API releases when advancing job processing versions.
5. Defaults are 60 PDF pages or slides, a 120-second parser wall timeout, one CPU thread, 4 GiB of virtual address space, 20 megapixels for standalone OCR, and up to 16 embedded pictures per job. Limits also cover 250 MiB of declared archive expansion, 400,000 extracted characters, and 320 chunks. OpenAI indexing reserves up to 1.5 million UTF-8 input bytes per account each UTC day including possible batch retries, and up to 20 indexing attempts. Tutor defaults include 12 turns per account per hour, a 12,000-byte context envelope, and up to 900 output tokens.
6. Run `python -m ai_buddy.knowledge.worker --backfill 100` from the API environment to enqueue at most 100 active, verified originals without existing jobs. Repeat until zero are queued. Backfill can incur model use in opted-in courses. Monitor recurring failures and temporary disk use. Keep the Milestone 1 delayed Storage cleanup scheduled and use reprocess after fixing configuration issues.
7. For an authorized OpenAI credential, set `RUN_LOCKIN_OPENAI_SMOKE=1` and run `pytest -q tests/test_knowledge.py -k live_openai_synthetic_smoke` in the API environment. It sends synthetic text for one embedding and three chat completions (initial answer, follow-up, and abstention). Standard tests and CI use deterministic providers.

### Extraction limits

Selective PDF OCR supplements native text and uses Tesseract's English and Korean language data. Standalone images use OCR. Supported Office and PDF pictures retain references and can contribute recognized text. Handwriting, rotated or low-contrast scans, charts, diagrams, Office shapes, and complex PDF equations or tables can be incomplete. Known omissions appear as warnings or failures. Picture descriptions and PDF formula enrichment are disabled. The preview provides block-level references and access to the original attachment.

The parser dependency audit reports Pillow 13.0.0 under CVE-2026-137940. The advisory covers ImageMath operations, which the parser does not use. No patched Pillow wheel was published on PyPI at verification. The parser audit job records an exception for this advisory and fails on other findings. [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)

## CPU worker deployment

Apply the stabilization migration before starting the new API and worker. Stop old workers before the replacement begins claiming jobs so publication uses the consent revision check. Build the worker from the repository root. The container uses a separate locked Python 3.12 CPU parser and Python 3.13 worker runtime. Supply a worker-only environment file with `SUPABASE_URL`, `WORKER_DATABASE_URL`, and `WORKER_STORAGE_KEY`. Include the provider and optional OpenAI key only for a worker that sends external requests.

```bash
docker build --platform linux/amd64 -f apps/parser/Dockerfile -t lockin-worker .
docker run -d --name lockin-worker --restart unless-stopped --stop-timeout 30 \
  --cpus 2 --memory 4g --env-file /run/secrets/lockin-worker.env \
  --mount type=bind,src=/absolute/path/to/docling-models,dst=/models,readonly \
  --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 lockin-worker
```

Keep this worker private without published ports. The worker health check runs `python -m ai_buddy.knowledge.worker --check` and verifies the database grants, primary server status, parser paths, and scratch configuration. The API readiness probe verifies the new migration before reporting ready. Monitor task phase, retry codes, and queue age with database access appropriate to operations. After SIGTERM, the worker cancels active work and cleans its scratch. An interrupted job can be reclaimed after its lease expires. A killed process can leave scratch for the bounded startup sweep. A published preview can be retried automatically after a transient provider failure and an in-flight response cannot publish vectors after its consent revision changes.

Use the same `npm run build` command for Vercel and CI. It selects Next.js’s Webpack build since Turbopack’s compilation port was blocked on the verification host. Confirm hosted OAuth, TLS, secret injection, parser cache, container startup, and one end-to-end upload before releasing. [Next.js build options](https://nextjs.org/docs/app/api-reference/cli/next#next-build-options)

## Learning workspace rollout

1. Apply `20270101080000_learning_workspace.sql` and `20270101081000_learning_note_attachments.sql` before starting the new API. Verify `/readyz` and keep the learning schema outside Data API exposure. The learning API uses the existing database role, Auth and Storage configuration. It requires no new bucket, service credentials, or worker.
2. Build the Next.js app with the locked npm workspace dependencies. Keep FastAPI on a host that can finish background jobs after a response and allows graceful shutdown. Learning work runs in the API process. An expired job can be retried from AI activity. Keep document processing on the existing CPU worker.
3. Run the mandatory integration suite with `RUN_SUPABASE_INTEGRATION=1` and `--require-mandatory`. Run the browser suite with the offline provider and worker running, against the production build. It covers the learning loop, recovery from a failed autosave, and a revision conflict between tabs on desktop and mobile.
4. Start with the offline provider on disposable data. External AI needs the existing server credentials and explicit per-course consent. Use synthetic material for any authorized live validation. Monitor pending duration, error codes, and reported token counts. Keep job configuration, model output, note content, student answers, and evidence out of logs.
