# LockIn Milestone 4 implementation report

**Status — partial implementation. The hosted application has an open incident.**

## Production incident

The production Render API returned HTTP 503 with `service_unavailable` on `/readyz`. The request on January 1, 2027 at 09:01:24 UTC carried request ID `a9417bdc-6775-4834-ab98-efd6ea5886de`. Supabase's pooler recorded `EAUTHQUERY`, “user not found in the database,” for the login name `ai_buddy_api.postgres` at the same time. The installed `ai_buddy_api` role authenticated using the correctly formed local project configuration and executed all five deployed readiness queries. This isolates the production failure to the Render API's malformed pooler login. Supabase requires the shared pooler username to use the role and project reference, while the database name belongs in the path. [Supabase connection URI formats](https://supabase.com/docs/guides/database/connecting-to-postgres)

| Production check | Observed result |
| --- | --- |
| Vercel public frontend | HTTP 200 |
| Render FastAPI liveness | HTTP 200 |
| Render readiness | HTTP 503 from FastAPI at 09:01 UTC. At 09:45 and 10:04 UTC Render returned HTTP 502 with `x-render-routing: no-deploy`. |
| Vercel-origin API preflight including Authorization | HTTP 200 with the expected origin |
| Unauthenticated courses request | HTTP 401 |
| Supabase Auth health and private bucket lookup | HTTP 200 from both |
| Hosted migrations | All five M1–M3 migrations through `20270101081000` recorded |
| Hosted database roles | API and worker can log in, have private schema usage, and have no RLS bypass |
| Render service inventory, environment, and runtime logs | CLI token expired |
| Vercel project environment, deployment configuration, and runtime logs | Team scope returned HTTP 403 |

The repository now rejects malformed shared-pooler usernames at configuration load and records the failing readiness dependency with a request ID and SQLSTATE when available. The hosted fix is to set Render's `DATABASE_URL` username to `ai_buddy_api.<project-ref>` with the existing role password, keep `/postgres` as the database path, and deploy the existing build. The same format applies to the separate worker role. The production configuration and authenticated production journey remain pending Render access. Hosted data and migration history have received read-only checks. [Render environment settings](https://render.com/docs/configure-environment-variables)

## Workspace and architecture

- Home starts with uploads, folder creation, recent documents, and links back to study activity. My Library supports nested folders, search, folder moves, and Trash with restore.
- File placement is independent of the immutable Storage and learning scope. Moving a file preserves its original key, processing revision, citations, and existing study history. Same-owner foreign keys enforce relationships. The API serializes tree moves and PostgreSQL rejects cycles.
- Documents open in a dedicated reader with direct access to explanations, the original where supported, extracted text, notes, flashcards, quizzes, and a document-scoped tutor. The original remains in private Storage.
- The existing worker runs document processing, per-unit explanation generation, recovery of interrupted file deletions, and delayed Storage rechecks. The rechecks retain the existing durable records. Production retirement of the Render maintenance schedule follows verification on the hosted worker.
- The English and Korean selector persists and translates the new workspace surfaces, sign-in, and settings. Study generation has a separate output-language preference. Portions of the previous notebook, practice, upload status, and tutor interfaces still use English.

## Page-by-page results

The API snapshots the parsed revision and selected PDF pages, PowerPoint slides, or sections. Each selected unit has an independent lease and up to three attempts. A restart can finish an interrupted unit without regenerating completed ones. Successful units are cached by source revision, unit, language, detail, provider, model, and prompt version. Missing text, unavailable units, and parser limitations are reported.

A two-page synthetic PDF passed the desktop browser round trip in offline mode. The downloaded artifact contained four pages in order. The original formula `P = I^2 R` remained extractable, and visual inspection confirmed readable Korean on the generated explanation page. Generated PDF text is rasterized using the browser's fonts. Original pages retain PDF content and layout, with interactive annotations removed. The sample uses the deterministic offline provider. Live explanation quality remains unevaluated.

PDFs support original, explanation-only, combined, and side-by-side views. PowerPoint and Word can use the text and structure emitted by the parser. PowerPoint visual rendering and combined export, direct vision-model input, and full equation typesetting in generated exports remain open.

## Adaptive learning results

Mastery v2 uses the first objective outcome for a distinct normalized prompt. Retakes, rubric grades, flagged and unavailable grades, and flashcard self-confidence remain separate observations. The integration case retook the same five questions and scored 100% on the second attempt. The original mastery estimate stayed fixed and all five questions appeared as repeat exposures.

The mistake notebook reads incorrect and partially correct submitted answers, with source citation availability, topic, and learning objective. Topics with weak performance or sparse first-attempt coverage drive recommendations. Private exam plans use selected folders and a daily study budget. The integration test confirmed the scheduled task, persisted completion, stale-edit protection, and cross-account denial. Independent mistake retries, resolution tracking, prerequisite-aware plans, persistent profile-level personalization, and larger assessment-quality evaluation remain open.

## Before and after

Both sets show a disposable local workspace with synthetic data.

| Screen | Before | After |
| --- | --- | --- |
| Authenticated home | [M3 overview](m04-screens/before-home.png) | [M4 upload-first home](m04-screens/after-home.png) |
| Document study | [M3 materials](m04-screens/before-materials.png) | [M4 explanations and source controls](m04-screens/after-explanations.png) |

[My Library](m04-screens/after-library.png) · [Saved study plan](m04-screens/after-plan.png) · [Alternating original and explanation PDF](m04-screens/energy-study-sample.pdf)

## Verification

| Check | Result |
| --- | --- |
| API unit, parser fixtures, and real disposable Supabase integration | 129 passed, one opt-in live OpenAI smoke skipped |
| Migration apply and upgrade preservation | Passed in a separate disposable database. Retained the seeded course, file, note, and pending cleanup record and checked private grants. |
| Worker recovery | Tested interrupted Storage deletes, a late-write recheck, a reclaimed per-unit explanation lease, and verified that completed units stayed intact. |
| Desktop browser journeys | Two passed. Covered sign-in, language persistence, private uploads and downloads, notes and autosave recovery, tutor citations, quizzes, flashcards, mistakes, study-plan persistence, folder Trash and restore, and PDF explanation export. |
| Mobile browser journeys | Two failed in Pixel 7 emulation. The note-draft save and file rename controls failed to activate. The journeys passed their preceding sign-in, upload, and navigation steps. |
| Frontend lint, types, and production build | Passed |
| npm and API dependency audits | No reported vulnerabilities |
| CPU parser dependency audit | One existing Pillow 13.0.0 ImageMath advisory. PyPI returned HTTP 404 for the upstream advisory's listed fixed version 13.1.0. [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) |

## Pending provider and billing design

BYOK should resolve an authenticated user's selected provider, model, and consent before sending any private content. Credentials need authenticated encryption and key versioning, with the encryption key managed outside PostgreSQL. Only the selected user's decrypted credential should reach that provider adapter. A provider-agnostic retrieval stage can use lexical search initially and add local, versioned embeddings later. Queries and stored vectors need a matching embedding model and dimension.

Pro should resolve entitlement from authenticated, signature-verified Stripe test-mode events recorded idempotently in PostgreSQL. A configurable Stripe price should drive checkout and the customer portal. AI admission needs an atomic budget reservation and per-user concurrency limit before a worker can use a platform credential. Live billing and paid infrastructure require owner authorization.

## Remaining acceptance criteria

| Area | Status |
| --- | --- |
| Hosted release and authentication | Correct Render configuration and verify service accounts, logs, worker connectivity, authenticated operations, and cron retirement |
| Folder-wide intelligence | Implement a durable multi-document snapshot, per-document analysis, synthesis, coverage, and folder actions for guides, practice, flashcards, and mock exams |
| Tutor and assessments | Add page and whole-folder tutor scope, stronger semantic question and objective validation, per-card topic attribution, and mock examinations |
| AI providers and subscription | Existing OpenAI and offline paths are implemented. Encrypted BYOK, Claude and Gemini adapters, provider-specific consent, Pro entitlements, usage budgets, Stripe test checkout and webhooks remain open |
| Generation reliability | Parsing, cleanup, and page explanations use the persistent worker. Existing tutor turns and M3 generation and semantic grading still depend on API-process execution |
| Release acceptance | Real hosted OAuth, bounded authorized live providers, evaluation of actual explanation quality, sandbox billing, and hosted worker interruption and recovery |
