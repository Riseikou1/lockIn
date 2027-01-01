# Milestone 3 engineering report

## Delivered

- Added course-level Materials, AI Tutor, Notebook, Practice, and Progress sections. The existing sign-in, private upload and storage lifecycle, document ingestion, search, and Tutor remain available.
- Built a Tiptap and KaTeX notebook with multiple private notes, revision-safe autosave, search, duplicate and delete actions, Markdown export, private course attachments, and per-tab recovery. Students can edit a generated draft, save it as a new note, append it to an existing note, or save a grounded Tutor turn with its citation references.
- Added learning topics, stable objectives, source associations, extraction proposals, and topic merging. Practice includes saved quizzes, resumable attempts, quiz explanations and citations, manually authored or generated flashcard decks, scheduled reviews, and activity history.
- Added two versioned migrations for learning records and notebook attachments, plus the typed `/v1/courses/{course}/learning` API. It covers `notes`, `topics`, `jobs`, `quizzes`, `attempts`, `decks`, and `progress`. Ownership uses composite course foreign keys, RLS, and identity verified by FastAPI. [Architecture and endpoint table](../architecture.md#learning-workspace)

## Assessment and reliability

Topic mastery version 1 computes a 0–100 estimate from durable graded outcomes and review events. Difficulty and recency weight quiz performance. Flashcard confidence supplies up to 15% of the estimate and cannot establish assessed mastery on its own. Attempt-count caps limit what one or two scored attempts can establish. Ratings schedule the next review at 10 minutes, 1 day, 3 days, or 7 days. Quiz submissions and review retries commit evidence once. [Mastery calculation and intervals](../architecture.md#review-and-mastery)

A structured provider contract, exact source validation, provider-consent revision checks, per-owner limits, timeouts, retries, and versioned jobs cover all learning generation. Objective answers use deterministic grading. Semantic grading uses a bounded rubric and can abstain. Questions flagged as ambiguous and questions with unavailable sources are excluded from grading. [Reliability and evidence design](../architecture.md#learning-workspace)

## Verification

Verification used local Supabase Auth, PostgreSQL/pgvector, Storage, the CPU document worker, and production Chromium. [Verification commands](../../README.md#verify)

| Check | Result |
| --- | --- |
| Milestone 2 baseline | 84 passed. The paid OpenAI smoke was the sole skip |
| Full backend, real Supabase integration and CPU parser fixtures | 123 passed, 1 paid-provider skip, 1 Starlette deprecation warning, 93.97 s |
| Production Chromium | 4 passed in 21.0 s, with the original materials and Tutor journey and the complete learning journey on desktop and mobile |
| Frontend and workflow checks | ESLint, TypeScript, production Webpack build, and actionlint passed |
| Dependency audits | npm reported zero vulnerabilities. The API audit reported zero known vulnerabilities. The parser audit reported the existing Pillow CVE-2026-137940 and found no other advisories with the documented exception |

The Milestone 2 Tutor fixture retained 8/8 retrieval hits, 8/8 correct answerable responses, 8/8 valid citations, and 4/4 correct abstentions. The scripted challenge retained 15/15 expected hits, 14/14 correct dispositions, 7/7 valid citations, and 7/7 correct abstentions. A worker cancellation test intermittently blocked its own heartbeat during synchronous HTTP calls. Running those calls off the worker event loop preserves its assertions and lets the heartbeat transaction release its lock.

### Offline learning measurements

These are single fixture observations from the final backend run. Elapsed time covers job execution through publication. Input and output units are the offline provider's token estimates.

| Fixture | Elapsed | Input units | Output units |
| --- | --- | --- | --- |
| Formula study draft | 12 ms | 392 | 67 |
| Five-question quiz | 28 ms | 444 | 695 |
| Five-card deck | 26 ms | 444 | 608 |
| One rubric check with abstention | 34 ms | 154 | 94 |

## Known limitations and deployment

- Evidence remains in its source language. The offline provider localizes supported labels and produces source-derived recall exercises. It abstains when a written paraphrase needs semantic judgment. Real-provider quality, latency, token use, and hosted OAuth require separate validation.
- Notebook attachments reuse verified course materials. Upload a new file in Materials before attaching it. Markdown export represents basic tables and formatting and may lose layout details held in the canonical JSON.
- A hard API interruption leaves jobs visible until their deadline. Students can retry after expiration. The existing standalone worker still handles document ingestion.
- Apply both migrations before starting the API and rebuilding Next.js. Use the existing Supabase roles, private bucket, and document worker. Hosted rollout and live calls remain pending. [Deployment requirements](../deployment.md#learning-workspace-rollout)

## Milestone 4 readiness

Stable topic and objective IDs, versioned result contracts, durable question-level outcomes, review histories, and separable mastery evidence provide a foundation for targeted practice and recommendations. The next milestone can use those records to select practice without relying on a mutable score alone. Live-provider calibration remains a prerequisite for assessing production grading and generation quality.
