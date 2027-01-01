# LockIn Milestone 5 implementation report

## Implementation

LockIn now runs as a Next.js frontend and one FastAPI web service with the existing Supabase project. The dedicated worker, recurring maintenance entry point, and separate parser application were removed from the runtime and CI. The new additive migration keeps legacy files, learning data, revisions, transcripts, outstanding jobs, and Storage cleanup records. An operator can inventory and reconcile old deletion records with the [deployment checklist](../deployment.md).

- **AI access.** Settings supports validating, saving, replacing, and removing encrypted credentials for OpenAI, Claude, and Gemini. Students can save multiple connections and set a default provider and model. AES-256-GCM uses a per-record nonce and binds credentials to a user, provider, and key version. The browser receives connection status, the selected model, a masked identifier, and validation time.
- **AI Chat.** General, document, and folder conversations support streamed answers, conversation history, renaming, deletion, copying, regeneration, cancellation, attachments, source citations, Markdown, code highlighting, and math. Document and folder requests require approval to share study content with the selected provider. Folder summaries persist each unit of work and list covered, partial, and unavailable files.
- **Extraction and learning.** PDF, DOCX, PPTX, TXT, Markdown, PNG, JPG/JPEG, and WEBP use bounded extraction and lexical retrieval. Page explanations run one unit at a time, preserve the original, and reuse matching saved results. Approved PDF page images support scans and diagrams. Notes, flashcards, quizzes, mistakes, and study plans remain accessible.
- **Permanent deletion.** A committed database marker closes access before private Storage deletion. Retries use the same object address. File-owned derived records are removed, while saved notes and conversation text remain. The current web app reads original files through an authenticated content endpoint. Confirmed folder deletion uses the displayed manifest and preserves material moved outside it.
- **Workspace.** The landing page, login, sidebar, home, library, chat, settings, and document desk use an original neutral and violet visual design. The document desk combines navigation, preview, and contextual chat on desktop and switches panels on mobile. UI language and AI output language are independent. LockIn Pro displays a coming-soon dialog at the proposed price of $9.99/month.

See the [architecture comparison](../architecture.md) for request flows, resource bounds, and the migration from the previous deployment.

## Provider contracts

The adapters use pinned HTTPX and each provider's documented HTTPS endpoints. OpenAI uses Responses streaming, Claude uses Messages streaming, and Gemini uses `streamGenerateContent`. Key validation is a model metadata lookup without user material. Account tier, model permission, quota, and actual inference availability are checked by the provider at use time. [OpenAI models](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [OpenAI Responses streaming](https://developers.openai.com/api/reference/resources/responses/streaming-events), [Claude models](https://platform.claude.com/docs/en/models/overview), [Claude streaming](https://platform.claude.com/docs/en/build-with-claude/streaming), [Gemini models](https://aistudio.google.com/docs/models), [Gemini generation](https://aistudio.google.com/api-reference/generate-content)

## Known limits and release checks

- Local extraction uses text and document structure. Office graphics, embedded charts, complex layout, and PDF content without text may require the original or approved image input. Word section locations follow document order rather than reproduced page layout. The app does not perform offline OCR.
- Interactive folder chat retrieves bounded evidence. Whole-folder summaries cover at most 30 files and 180 provider steps and report coverage. Interactive vision sends up to three images. Scanned PDF folder summaries advance one image page per request.
- Stored account keys depend on the Render encryption key. The [deployment checklist](../deployment.md) documents retention and future rotation. Older versions remain readable while their server-side secrets are retained.
- Existing tutor messages remain visible from the legacy history disclosure. Existing historical signed links may remain valid until expiry or original object removal. User-visible deletion does not alter provider retention or managed backups.
- The Python audit reports Pillow 13.0.0's ImageMath advisory. The application uses image verification, resizing, and rendering in the bounded parser and does not evaluate ImageMath expressions. CI exempts that one advisory pending an available fixed release. [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
- Hosted Google and Kakao consent/callback, live provider inference, hosted Render streaming behavior, and hosted Vercel deployment need owner-authorized verification. No production migration, service removal, environment change, billing, or purchase was performed.

## Verification

| Check | Result |
| --- | --- |
| Single FastAPI service | Started against disposable local Supabase and returned ready. No worker, scheduler, or separate parser service was started |
| Backend | 112 passed, including byte and page limits, all required formats, provider contracts over deterministic mock transports, key isolation and redaction, retrieval, durable progress, explanations, Storage deletion and retry, and learning workflows |
| M4-to-M5 upgrade | Passed with prior migrations and seeded legacy data. The test preserved a Trash folder and its material, a note, and a cleanup record. It released an interrupted knowledge job lease |
| Chromium | Eight desktop and mobile browser tests passed. A separate desktop and mobile library run passed after the final folder cleanup change |
| OAuth | Desktop and mobile tests verified Google and Kakao initiation and the configured callback parameter. Local Supabase email authentication was exercised end to end |
| Frontend and dependencies | Lint, type checks, production build, locked npm install, and npm audit passed. The Python audit passed with the documented Pillow exception |
| Docker and hosted CI | The local Docker build was blocked by access to the Docker daemon. The workflow was updated and its application checks ran locally. A hosted GitHub Actions run remains pending |

## UI comparison

The before images come from the checked-in Milestone 4 release evidence. The after images use synthetic local study materials and deterministic mock AI responses in the browser suite.

| View | Before | After |
| --- | --- | --- |
| Home | [M4 home](m05-screens/before-home.png) | [M5 home](m05-screens/after-home.png) |
| Library | [M4 library](m05-screens/before-library.png) | [M5 library](m05-screens/after-library.png) |
| Public pages |  | [Landing](m05-screens/after-landing.png), [Dark sign-in](m05-screens/after-sign-in.png) |
| Study workspace |  | [Desktop document chat](m05-screens/after-document-chat.png), [Mobile document chat](m05-screens/after-mobile-chat.png), [Folder summary and coverage](m05-screens/after-folder-chat.png), [Saved page explanations](m05-screens/after-explanations.png) |
| AI settings |  | [BYOK and Pro placeholder](m05-screens/after-settings.png) |
