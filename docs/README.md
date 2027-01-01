# LockIn product roadmap

[Run the LockIn workspace](../README.md) and see the [architecture](architecture.md).

An agentic learning workspace that helps students organize course materials, take notes, understand concepts, practice, and adapt their study plans based on progress.

## Core product

- Hierarchical personal folders and persistent private file storage
- Multimodal document ingestion (PDF, PPTX, DOCX, images, text)
- Source-grounded AI tutor and searchable knowledge base
- Rich-text academic notebook
- Quizzes, flashcards, assessment, and mastery tracking
- Page and section explanations, mistake review, and evidence-based study planning in the local M4 implementation
- Original, responsive academic workstation interface

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, TypeScript, Tailwind CSS, shadcn/ui |
| Editor | Tiptap, KaTeX |
| Backend | FastAPI, Python |
| Database | PostgreSQL, pgvector (Supabase) |
| Auth & storage | Supabase Auth and Storage |
| Document ingestion | Docling, selective OCR/vision fallback |
| AI | Provider-independent LLM adapter |
| Background jobs | Persistent Python worker queue |
| Deployment | Vercel + backend hosting |

## Development roadmap

| Milestone | Target | Scope |
|---|---|---|
| M1 — Foundation | Jan 1–5 | Project setup, original UI, authentication (Google/Kakao first), course workspaces, database, private file uploads |
| M2 — Knowledge Engine | Jan 6–10 | Document parsing, OCR, chunking, embeddings, retrieval, source citations, AI tutor |
| M3 — Learning Workspace | Jan 11–15 | Implemented locally with persistent rich-text notes, source-bound practice, assessment history, and topic mastery. [Engineering report](milestones/M03-report.md) |
| M4 — Adaptive Study Agent | Jan 16–19 | In progress. See deployed incident findings, implemented workflows, and open acceptance criteria in the [M4 report](milestones/M04-report.md). |
| M5 — Competition Release | Jan 20–22 | Integration tests, evaluation, UI polish, deployment, 3–5-page application, one-minute demo video |

Dates are targets for January 2027. Detailed requirements and acceptance criteria will be defined in each milestone's implementation prompt.

## Future extensions

Real-time collaboration, Apple and additional social sign-in, voice tutoring, lecture transcription, interactive visualizations, presentation defense mode, GitHub analysis, and calendar integration.

## Product principles

- Prioritize a reliable learning loop over feature count.
- Ground AI-generated content in accessible source references.
- Keep user data private and isolate course workspaces.
- Use a distinct interface and original implementation; respect third-party licenses.
- Keep LockIn separate from tmkAI and clarify competition IP terms before submission.

## Competition

Kookmin University — My AI Study Buddy (AI Solution Track)

Submission deadline: January 22, 2027.

Official notice: https://www.kookmin.ac.kr/user/kmuNews/notice/5/12781/view.do?currentPageNo=1

- [Milestone 5 implementation report](milestones/M05-report.md)
