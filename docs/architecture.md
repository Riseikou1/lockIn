# Foundation architecture

| Path | Responsibility |
| --- | --- |
| `apps/web` | Next.js App Router, TypeScript, Tailwind, locally styled shadcn/ui primitives, and Playwright |
| `apps/api` | FastAPI request contracts, trusted Auth lookup, scoped PostgreSQL access, file validation, Storage operations |
| `supabase/migrations` | The authoritative schema, RLS, constrained API role, and private bucket |
| `.github/workflows/ci.yml` | Locked install, lint, types, build, audits, tests, and a disposable local stack |

## Authentication and tenant boundaries

The browser Auth client uses Supabase PKCE. The Next.js callback exchanges the authorization code for cookies and redirects to the fixed `/workspace` route. The Next.js proxy refreshes cookies for workspace routes, and the protected layout checks the user with Supabase Auth. The browser sends its access token to FastAPI over HTTPS in production. FastAPI asks `/auth/v1/user` to verify that token and uses the returned user UUID. Auth metadata can supply an account display label and carries no ownership authority.

FastAPI connects as `ai_buddy_api`. This PostgreSQL role has no service-role membership, table ownership, or RLS bypass. Every library transaction sets the verified UUID in a transaction-local database setting. RLS checks that setting before permitting reads or writes. The Data API uses separate authenticated-role RLS based on `auth.uid()`. Direct clients may read their own course and file metadata and create or edit their own active course title and description. File readiness, identity, and deletions are controlled by the FastAPI lifecycle.

The private `course-materials` bucket grants authenticated reads only when a visible material is verified and its course is active. FastAPI uses the user token to request 60-second signed attachment links by default. Treat such links as bearer URLs until they expire. The platform secret is held in FastAPI and used for bucket readiness and validated Storage mutations only. PostgreSQL validates ownership on the corresponding metadata before any mutation. Keep all credential values out of repository files, access logs, browser configuration, and CI artifacts.

## Storage lifecycle

1. A raw file upload supplies a caller-generated retry UUID. FastAPI checks course access, bounds the raw request, rejects unsafe display names, and validates the selected format. It computes SHA-256 for retry identity. Validation examines container or file structure and stores the original bytes. The service does not extract document text, render documents, scan for malware, or submit contents to another service. Downloads use attachment disposition.
2. A transaction reserves a row with an immutable server-generated file UUID, the validated byte count and type, and the request UUID. The object key is derived in PostgreSQL as `owner_id/course_id/file_id`. Retrying with different bytes or a different format returns `409`.
3. A second transaction locks the course across the Storage operation. The lock serializes uploads and destructive changes within that course across API instances. Storage receives a create-only upload. The API checks recorded byte count and MIME type before committing `uploaded`. An uncertain response leaves a recoverable row. A retry with identical bytes can verify the object that already exists. Concurrent requests for the same retry UUID share the row.
4. Deletion first commits `deleting`, so the bucket policy stops issuing new download links even if cleanup fails. A separate step removes the object through the Storage API, records its key for a delayed recheck, and then deletes metadata. Course deletion performs this step for each file and removes the course after all files are gone. Foreign keys restrict deletion while dependent metadata exists. This also means an account with courses must have its courses removed before an operator deletes the Auth user.
5. A timed-out Storage request could still complete upstream. The delayed recheck keeps the object address durably until the maintenance command repeats the removal after 24 hours. The command is idempotent across failures, and retries keep their record until Storage acknowledges removal. Monitor failures and the private cleanup queue when hosting the app.

Files marked `uploading`, `failed`, or `deleting` appear in the course but cannot be downloaded. Pending rows can be removed. The default upload maximum is 25 MiB. An operator may set `MAX_UPLOAD_BYTES` up to the 50 MiB migration and local Storage ceiling. The validator also limits image dimensions and Office archive expansion and rejects macro components, embedded Office payloads, and executable entries.

The immutable `materials.id` is a future foreign-key target for processing jobs, document revisions, and derived artifacts. Only rows in `uploaded` are eligible for a future processing handoff. Retrieval tables and their pgvector indexes can live in a later Supabase migration keyed by the same source ID. File-format validation and Storage transport live in separate modules so a later worker can consume verified originals independently.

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

Errors use `{ "error": { "code": "…", "message": "…", "request_id": "…" } }`. Typical statuses are `401` for missing or rejected authentication, `404` for unavailable resources, `409` for a lifecycle or retry conflict, `413` for oversized uploads, `415` for unsupported type or invalid file structure, `422` for invalid input, and `503` for dependency failure or pending storage cleanup. Logs use route templates and request IDs with status and timing. Keep HTTP access logging disabled at the app level and avoid recording request bodies, headers, OAuth codes, or signed URLs at the gateway.
