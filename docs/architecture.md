# LockIn architecture

| Path | Responsibility |
| --- | --- |
| `apps/web` | Next.js App Router, TypeScript, Tailwind, locally styled shadcn/ui primitives, and Playwright |
| `apps/api` | FastAPI request contracts, trusted Auth lookup, scoped PostgreSQL access, file validation, Storage operations |
| `apps/parser` | Isolated Linux x86-64 Python 3.12 CPU environment for Docling and OCR |
| `supabase/migrations` | The authoritative schema, RLS, constrained API role, and private bucket |
| `.github/workflows/ci.yml` | Locked install, lint, types, build, audits, tests, and a disposable local stack |

## Authentication and tenant boundaries

The browser Auth client uses Supabase PKCE. The Next.js callback exchanges the authorization code for cookies and redirects to the fixed `/workspace` route. The Next.js proxy refreshes cookies for workspace routes, and the protected layout checks the user with Supabase Auth. The browser sends its access token to FastAPI over HTTPS in production. FastAPI asks `/auth/v1/user` to verify that token and uses the returned user UUID. Auth metadata can supply an account display label and carries no ownership authority.

FastAPI connects as `ai_buddy_api`. This PostgreSQL role has no service-role membership, table ownership, or RLS bypass. Every library transaction sets the verified UUID in a transaction-local database setting. RLS checks that setting before permitting reads or writes. The Data API uses separate authenticated-role RLS based on `auth.uid()`. Direct clients may read their own course and file metadata and create or edit their own active course title and description. File readiness, identity, and deletions are controlled by the FastAPI lifecycle.

The private `course-materials` bucket grants authenticated reads only when a visible material is verified and its course is active. FastAPI uses the user token to request 60-second signed attachment links by default. Treat such links as bearer URLs until they expire. FastAPI uses a server-side Storage credential for bucket readiness and validated mutations. The worker uses its server-side Storage credential to stream verified job objects. PostgreSQL validates ownership on the corresponding metadata before any mutation. Keep all credential values out of repository files, access logs, browser configuration, and CI artifacts.

## Storage lifecycle

1. A raw file upload supplies a caller-generated retry UUID. FastAPI checks course access, bounds the raw request, rejects unsafe display names, and validates the selected format. It computes SHA-256 for retry identity. Validation examines container or file structure and stores the original bytes. The upload request leaves document extraction to a separate worker. Downloads use attachment disposition.
2. A transaction reserves a row with an immutable server-generated file UUID, the validated byte count and type, and the request UUID. The object key is derived in PostgreSQL as `owner_id/course_id/file_id`. Retrying with different bytes or a different format returns `409`.
3. A second transaction locks the course across the Storage operation. The lock serializes uploads and destructive changes within that course across API instances. Storage receives a create-only upload. The API checks recorded byte count and MIME type before committing `uploaded`. An uncertain response leaves a recoverable row. A retry with identical bytes can verify the object that already exists. Concurrent requests for the same retry UUID share the row.
4. Deletion first commits `deleting`, so the bucket policy stops issuing new download links even if cleanup fails. A separate step removes the object through the Storage API, records its key for a delayed recheck, and then deletes metadata. Course deletion performs this step for each file and removes the course after all files are gone. Foreign keys restrict deletion while dependent metadata exists. This also means an account with courses must have its courses removed before an operator deletes the Auth user.
5. A timed-out Storage request could still complete upstream. The delayed recheck keeps the object address durably until the maintenance command repeats the removal after 24 hours. The command is idempotent across failures, and retries keep their record until Storage acknowledges removal. Monitor failures and the private cleanup queue when hosting the app.

Files marked `uploading`, `failed`, or `deleting` appear in the course but cannot be downloaded. Pending rows can be removed. The default upload maximum is 25 MiB. An operator may set `MAX_UPLOAD_BYTES` up to the 50 MiB migration and local Storage ceiling. The validator also limits image dimensions and Office archive expansion and rejects macro components, embedded Office payloads, and executable entries.

## Knowledge lifecycle

- An `uploaded` state transition creates a durable job in the same transaction. Each original has one job with a generation UUID, attempt counter, version, phase, and a renewable 45-second lease. The private claim function returns a lease and job identity using `FOR UPDATE SKIP LOCKED`. Three interrupted claims exhaust the retry budget. Transient Storage and embedding errors use bounded backoff. An embedding failure can publish a lexical preview while the same job generation retries.
- The worker logs into PostgreSQL as `ai_buddy_worker`. It receives a verified object key only while the claimed material is uploaded and its course is active. The download must match the stored size and SHA-256. The parser subprocess receives a local file, allowlisted runtime environment, resource limits, and no inherited sockets. It installs Linux seccomp before loading document libraries and fails closed if installation fails. OCR subprocesses inherit the filter. Worker transactions bind the owner and lease. The worker has no direct access to courses or tutor conversations.
- A short publication transaction locks the course, material, and live job in that order, replaces the published revision, and finishes the job together. Parsing and provider requests run outside database locks. Existing search remains available while a replacement processes. An indexing outage preserves a prior complete index. A monotonically increasing course-consent revision fences externally generated embeddings before each batch and at publication, including after revocation and regrant. Pre-migration materials can be queued individually or by a bounded operator command.
- Revisions contain normalized blocks, Markdown, warnings, parser and chunker settings, model identity, and timings. Chunks carry locators, an ordinal, estimated tokens, checksum, and optional 1,536-dimensional embeddings. Exact cosine and lexical containment are combined by reciprocal ranks with early source diversity. Search and preview can use a local-only revision. Tutor retrieval requires a compatible embedding model, an active course, and an uploaded material within the source selection.
- Existing originals use the filename recorded at migration time. Evidence locators are 1-based PDF pages or PowerPoint slides when provided by Docling. DOCX and text use extracted block ordinals with headings or image references. The UI renders normalized text as text nodes and links to the original-file download action.
- Deletion first hides the original, cancels processing, deletes derived data, and removes text from assistant turns which cited the material. Course deletion cascades conversations. Reprocessing replaces chunk IDs. Prior citations then show as unavailable in the thread. Canceling a reprocess can leave the prior revision available.
- Tutor turns are persistent and idempotent by request UUID. Each turn retrieves fresh evidence and uses up to three prior questions to resolve a referential follow-up. Submission returns `202` and the browser polls for a terminal state. PostgreSQL enforces one pending answer per account and a bounded hourly allowance. An interrupted API process leaves a pending turn that expires as failed. Canceling suppresses publication. The answer path rechecks every offered chunk against the current revision and stores citation offsets for validated exact quotes.
- The model selects and orders source statements from an untrusted data envelope with no tools. Citation validation rejects fabricated chunk IDs, invalid quote offsets, and model-supplied citation markers. A separate grounding pass requires a complete matching source statement, checks topic overlap, screens suspicious instructions, and detects simple direct numeric and polarity conflicts in the offered excerpts. A well-formed answer that fails grounding becomes an abstention. A malformed citation leaves the turn failed.
- Published claims use the original source wording and order. Guide mode asks the provider to order cited premises before conclusions. The tutor can cite English or Korean text and localizes abstentions. Cross-language paraphrases and novel inferences fall outside this extractive contract. Topic and conflict checks are conservative heuristics over retrieved content.
- Turn records track nullable retrieval and generation durations in milliseconds and grounding time in microseconds. Retrieval includes query embedding and scoped database search. Chat usage fields record reported provider tokens or deterministic fixture estimates. No secondary LLM call is required.

## Endpoints

`/docs` serves the FastAPI OpenAPI UI. API routes require `Authorization: Bearer <access_token>` except the probes. Course input is `{ "title": "...", "description": "..." }`; title is 1–100 characters and description is optional up to 1,000 characters. `/v1/courses` accepts a case-insensitive `q` and `sort=recent|title|oldest`. File rename input is `{ "display_name": "lecture.pdf" }`.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/healthz`, `/readyz` | Process liveness and database/Auth/private bucket readiness |
| GET | `/v1/me`, `/v1/limits` | Current account and upload limits |
| GET, POST | `/v1/courses` | List courses or create a course (`201`) |
| GET, PATCH, DELETE | `/v1/courses/{course}` | Read, edit, or fully remove a course (`204` on deletion) |
| GET | `/v1/courses/{course}/files` | List material metadata, including lifecycle states |
| PUT | `/v1/courses/{course}/files/uploads/{upload_id}` | Upload raw bytes; supply the URL-encoded original filename in `X-Filename` |
| GET, PATCH, DELETE | `/v1/courses/{course}/files/{file}` | Read metadata, rename, or remove the original (`204` on deletion) |
| POST | `/v1/courses/{course}/files/{file}/download` | Issue `{ "url": "…", "expires_in": 60 }` for the original |

Knowledge routes are relative to `/v1/courses/{course}` and use the same verified bearer authentication.

| Method | Path | Result |
| --- | --- | --- |
| GET, PUT | `/knowledge/config` | Provider availability and stored consent. PUT accepts `{"allow_openai": true}` |
| POST, DELETE | `/files/{file}/processing` | Queue/reprocess (`202`) or cancel pending work |
| GET | `/files/{file}/preview?offset=0` | Published text blocks with provenance, warnings, and `next_offset` |
| GET | `/knowledge/search?q=term&material={file}&limit=16` | Lexical results with optional file filter |
| GET | `/knowledge/evidence/{chunk}` | Current excerpt, original filename, material ID, revision, and locator |
| GET, POST | `/tutor/conversations` | List or create conversations with optional `source_ids` |
| GET, POST | `/tutor/conversations/{id}/turns` | Latest 40 turns (optional `before` timestamp), or submit a question (`202`) |
| DELETE | `/tutor/conversations/{id}/turns/{turn}` | Cancel a pending answer |

A turn input includes `request_id`, `text`, `mode` (`explain` or `guide`), and `source_ids`. Set `source_ids` to `null` for all indexed files, or send up to 32 material IDs. An unchanged request UUID returns the existing turn. A new UUID retries a failed or canceled turn. An answer moves from `pending` to `complete`, `insufficient`, `failed`, `canceled`, or `source_removed`. Material responses keep upload `status` and add a `processing` object with the phase, attempt count, safe error code, and published preview and index availability.

Errors use `{ "error": { "code": "…", "message": "…", "request_id": "…" } }`. Typical statuses are `401` for missing or rejected authentication, `404` for unavailable resources, `409` for a lifecycle or retry conflict, `413` for oversized uploads, `415` for unsupported type or invalid file structure, `422` for invalid input, and `503` for dependency failure or pending storage cleanup. Logs use route templates and request IDs with status and timing. Keep HTTP access logging disabled at the app level and avoid recording request bodies, headers, OAuth codes, or signed URLs at the gateway.
