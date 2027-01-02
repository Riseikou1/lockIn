# LockIn architecture

| Capability | Milestone 4 | Milestone 5 |
| --- | --- | --- |
| Hosting | Vercel frontend, Render API, separately run worker and maintenance schedule, separate CPU parser environment | Vercel frontend and one Render FastAPI web service, with the existing Supabase project |
| Extraction | Worker claims jobs, invokes Docling and Tesseract, and may build embeddings | A student request runs a time- and memory-limited extraction child process for up to four units. PostgreSQL stores progress and a searchable revision |
| Retrieval | Lexical search and optional OpenAI embeddings | Bounded lexical retrieval across selected files. Existing revisions and embeddings remain in PostgreSQL until their source is deleted |
| AI key | Operator-supplied OpenAI key or offline demo | Account-owned, encrypted OpenAI, Claude, and Gemini keys with one selected default. FastAPI makes outbound requests using the selected user's credential |
| Tutor | Course-scoped tutor with persisted turns | General, document, and folder conversations with streaming. Legacy tutor history remains readable from the course chat view |
| Whole-folder work | No complete folder synthesis | Snapshot, incremental file summaries, coverage states, and a final streamed synthesis. A refresh can resume from persisted progress |
| Page explanations | Background worker leases | One page or section per explicit request. Completed units are cached by source revision, language, model, detail, and image setting |
| Deletion | Trash, deferred Storage reconciliation, worker retries | Permanent removal with a committed access fence before Storage deletion. User-visible retry list, plus an operator-run reconciliation command for legacy records |
| Billing | Future design | Account-bound Dodo checkout, signed webhooks, verified paid periods, customer portal, and metered managed AI |

## Request paths

```mermaid
flowchart LR
  Browser["Next.js on Vercel"] -->|Bearer token and HTTPS| API["Single FastAPI web service on Render"]
  Browser -->|OAuth and session| Auth["Supabase Auth"]
  API -->|Validate session| Auth
  API -->|Owner-scoped queries| PG["Supabase PostgreSQL"]
  API -->|Private objects| Files["Supabase Storage"]
  API -->|Bounded local request| Parse["Extraction child process"]
  API -->|Selected user's key and approved context| Provider["OpenAI, Claude, or Gemini"]
  Provider -->|Text deltas and usage| API
  API -->|NDJSON stream| Browser
```

Extraction uses pypdf, python-docx, python-pptx, Pillow, and the Python standard library. PDFium renders PDF pages for approved vision requests. Current bounds include 25 MiB uploads by default, 60 PDF pages or slides, two concurrent extraction or rendering operations, four in-flight provider requests per API process, one provider request per user per process, and a 45-second provider response deadline. A folder snapshot covers up to 30 files and 180 provider steps. The coverage list marks files omitted when those bounds or extraction limitations prevent full coverage.

FastAPI verifies the Supabase bearer token and sets the authenticated owner inside each PostgreSQL transaction. API credentials live in a non-exposed schema with ownership policies. AES-256-GCM binds ciphertext to the owner, provider, and key version. Chat treats source text, images, and earlier model output as study data. The provider sees a fixed system instruction and only sources selected with the student's consent. LockIn exposes no tools to the model. The browser renders Markdown, code, and math with raw HTML and remote image loads disabled.

Files become inaccessible when the deletion marker commits. Processing publication checks the live material and request lease. File-owned derived rows cascade or are removed when the marker commits. A Storage publication trigger checks the material reservation before a private object can appear. Thread history preserves the student's messages and completed replies, while deleted sources are detached and affected replies are excluded from future model context. Folder removal retains hidden course records where legacy foreign keys require them for notes, practice history, older tutor transcripts, and files moved out of the folder.
