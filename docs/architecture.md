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
5. A timed-out Storage request could still complete upstream. The worker finds interrupted logical deletions, locks the source course during the Storage operation, and retains the exact object address for a recheck after 24 hours. Delayed rechecks skip claims held by another process and skip existing material addresses. Acknowledged removal clears the recheck. The pending state or recheck survives worker restarts.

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

## Learning workspace

Migration `20270101080000_learning_workspace.sql` adds fourteen private tables for notes and revision snapshots, topics and objectives, learning jobs, quizzes and questions, attempts and answers, decks and cards, review sessions and events, and learning evidence. Migration `20270101081000_learning_note_attachments.sql` adds course material links. All use owner and course scopes with RLS. Composite foreign keys bind related records to the same course. Course removal cascades learning data inside the existing deletion lifecycle. The API verifies authenticated identity on every route. Supabase's client roles cannot select or mutate learning tables.

**Notebook.** Tiptap JSON is canonical. The server accepts a bounded node, mark, and attribute allowlist. The editor disables links and embedded images. KaTeX receives size and expansion limits with trust disabled. Markdown export supports core blocks, checklists, simple tables, code and math. The JSON editor retains richer layout details such as table spans. Notebook attachments reference existing verified course files. They use the same short-lived signed download flow as Materials. Deleting an original removes its attachment links.

The client debounces writes for 650 ms. Each update includes an expected revision and mutation UUID. The API commits the new revision snapshot and updated document together. An identical retry acknowledges a committed write when it is still the current revision. A stale revision returns `409`. A per-tab recovery journal stores an unconfirmed packet and newer edits in session storage. The client retries the unconfirmed packet first and keeps edits made during that request. A conflict can be resolved by creating a copy or loading the current server revision. Notes can change across tabs through separate revision-controlled requests.

**Evidence.** Draft sections, quiz items, and generated flashcards use verbatim source statements. Each citation stores a chunk UUID, material UUID, revision UUID, and offsets. Validation checks each statement against the evidence included in the model request and the full source chunk. Publication rechecks the referenced chunks against active revisions while holding the course lock. Reads resolve excerpts through scoped retrieval. A deleted or superseded chunk yields an unavailable citation. Stale unpublished drafts cannot be saved. Previously saved notes retain their edited text. Source-stale questions are excluded from new grading. Source-stale flashcards need an edit or replacement before review. Previously submitted scores and review events remain historical records.

**Topics.** Active topics are unique by normalized name. A conservative similarity check catches reordered names, simple plurals, and near matches. Merging moves objectives, quiz and deck links, citations, and evidence to the destination. Removing a topic archives it and preserves historical links. Topic extraction produces proposals for review. Manual and extracted learning objectives have stable IDs. Material-only quizzes create or reuse a source-named topic.

**Generation and grading.** A shared structured provider interface covers notes, practice, topic proposals, and optional semantic grading. The API reserves an idempotent pending record before scheduling work. Each owner may have one pending learning job across courses and start up to 16 jobs per rolling hour. Each API process permits four simultaneous learning jobs. Model calls have a 20-second timeout and at most one transient retry. A job has a 110-second execution budget and a 120-second persistent deadline. An interrupted process leaves a pollable pending record that expires and can be retried with a new request UUID. Cancellation suppresses late publication. External jobs check course consent and its revision before calls, while awaiting responses, and at publication. Jobs store reported model usage or offline estimates and elapsed milliseconds.

Generation uses the Knowledge Engine's scoped lexical retrieval with source diversity. It uses the configured context byte limit, generally 12,000 bytes, and up to 6,500 completion tokens. Questions use checked answer spans and source-derived prompts. The API validates question count, types, duplicate stems and options, answer disclosure, and exact citations. Extractive output keeps the original evidence language. The offline provider localizes note titles and quiz directions for English, Korean, Spanish, French, German, Japanese, Simplified Chinese, and Mongolian. Quiz metadata and options are public to the course owner, with solution fields returned only in a submitted attempt. A submission transaction writes grades and evidence once. Objective grading is normalized exact matching, with case and operators preserved for formula-like answers. Open-ended short answers can use a schema-constrained, 0–2-point rubric with feedback, missing concepts, and misconceptions. A grading request has a 32,000-byte input cap and 4,500 output tokens. Students can flag ambiguous questions, and the grader can abstain. Excluded items contribute zero available points and no mastery evidence. Offline grading abstains when a paraphrase requires semantic judgment.

### Review and mastery

| Rating | Next due | Confidence evidence |
| --- | --- | --- |
| Again | 10 minutes | 0 |
| Hard | 1 day | 0.35 |
| Good | 3 days | 0.70 |
| Easy | 7 days | 1 |

Ratings are unique per session and card. A new session resumes an unfinished session created in the last ten minutes. Older sessions close automatically when the learner starts again. A review commits the rating, due date, and optional topic evidence together. Card text edits reset its due date and detach citations for the earlier wording.

Mastery version 2 counts each normalized question prompt once per topic and question type. It uses the first objective outcome and the stored difficulty weights 1.0, 1.25, and 1.5. Flagged first exposures stay in the denominator when objective evidence exists. Repeated practice, rubric grades, unavailable grades, and flashcard confidence remain visible as separate counts. Retakes keep their original grades and cannot improve mastery for the same prompt. The estimate is capped at 84 after one contributing attempt and 94 after two. Bands are weak below 40, developing from 40, proficient from 65, and strong from 85. Folder mastery averages assessed topics.

### Learning API

All paths in this table start with `/v1/courses/{course}/learning`.

| Method | Path | Result |
| --- | --- | --- |
| GET, POST | `/notes` | Search or create notes. Creation can copy a note, accept a job draft, or save a tutor turn |
| GET, PUT, DELETE | `/notes/{note}` | Retrieve, save by revision, or delete with the current revision |
| GET, PUT, DELETE | `/notes/{note}/attachments`, `/notes/{note}/attachments/{material}` | List, attach, or detach private course materials |
| GET, POST | `/topics` | List or create topics with objectives |
| PUT, DELETE | `/topics/{topic}` | Edit or archive |
| POST | `/topics/{topic}/merge`, `/topics/from-job/{job}` | Merge into a topic or accept generated proposals |
| GET, POST | `/jobs` | Recent requests or submit structured generation |
| GET, DELETE | `/jobs/{job}` | Read status or cancel a pending job or an unpublished draft |
| POST | `/jobs/{job}/retry` | Repeat failed or canceled generation with a new request UUID |
| GET, POST | `/quizzes`, `/quizzes/{quiz}/attempts` | List quizzes or start/resume an attempt |
| GET | `/attempts`, `/attempts/{attempt}` | List attempts or get their version-appropriate question and result fields |
| PUT, POST | `/attempts/{attempt}/answers/{question}`, `/attempts/{attempt}/submit` | Save progress or submit for objective and optional rubric grading |
| GET, POST, PUT | `/decks`, `/decks/{deck}` | List, create, or organize decks |
| GET, POST, PUT, DELETE | `/decks/{deck}/cards`, `/decks/{deck}/cards/{card}` | List, create, edit, or remove cards |
| GET, POST | `/decks/{deck}/reviews`, `/decks/{deck}/reviews/sessions` | Review history or start a session |
| PUT, POST | `/decks/{deck}/reviews/sessions/{session}/cards/{card}`, `/decks/{deck}/reviews/sessions/{session}/finish` | Record a rating or end the session |
| GET | `/progress` | Versioned mastery, assessment history, and review activity |
| GET | `/mistakes` | Incorrect and partially correct submitted answers, including current citation availability |

## Document-oriented library

Existing course records function as stable learning scopes. The M4 folder migration adds an owner-bound parent foreign key and a soft Trash timestamp to a course. Folder writes serialize through an owner-specific transaction lock. A database trigger rejects ancestor cycles. Trash hides the subtree from library queries and restoration reveals it again.

A displayed folder location on a material is separate from its immutable owning course and Storage key. The move endpoint requires an uploaded original and a visible destination of the same tenant. Notes, assessments, processing revisions, and citations stay attached to their original learning scope. The legacy destructive course endpoint refuses to delete a course with children or file placements that would break this arrangement. The app uses folder Trash.

The authenticated endpoints are `/v1/folders`, `/v1/folders/{id}/restore`, `/v1/library/files`, `/v1/library/files/{id}/folder`, and `/v1/library/activity`. The original viewer uses a short-lived signed link, reads bytes directly in the browser, and revokes its object URL on close.

## Page and section explanations

`/v1/courses/{course}/files/{material}/explanations` reads and creates explanation jobs. The catalog resolves a parsed revision into PDF pages, PowerPoint slides, or section boundaries. Unmapped source blocks and original page counts missing from older revisions are reported. An explicit selection is snapshotted with language, detail, model, source revision, and prompt version. A page with no usable source text remains in the coverage report.

Each selected unit is independently claimable by the existing worker. A 45-second lease is renewed during model calls. PostgreSQL fences publication by lease, source revision, and OpenAI consent revision. A crash leaves completed units intact and lets another worker reclaim the interrupted unit. Each unit has at most three attempts with a retry delay. Pause and cancel revoke leases. Jobs reserve up to 150 units per account each day and take at most 10,000 extracted UTF-8 bytes per unit. Unchanged successful units can be reused for the same revision, locale, detail, provider, model, and prompt version. Output token usage is stored per unit.

Original excerpts are checked against the supplied source blocks. Structured explanations distinguish teaching examples from source excerpts. In the PDF workspace, the learner can open a matching original page beside or above an explanation. PDF export copies the selected originals in order and adds paginated explanation pages rendered locally with the browser's fonts. Copied PDF page annotations and additional actions are removed during export. Word, PowerPoint, and images can use extracted sections or slide text. The explanation provider receives extracted and OCR text in this implementation.

## Adaptive study planning

Submitted quiz answers are the authoritative mistake history. The mistake view links back to the attempt and resolves citations against the current source revision. Goals and practice history remain in the existing private learning tables. Study-plan generation prioritizes weak measured topics, topics with sparse first-attempt coverage, and folders awaiting topic discovery. It fits tasks before the exam using the student's daily and session time. Planning is deterministic and runs on demand. The plan and its tasks persist in an owner-scoped table, with a revision check before edits or replacement.
