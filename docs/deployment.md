# Supabase, OAuth, and deployment checklist

Use a dedicated AI Buddy Supabase project and deployment. The product code and CSS artwork are original to this workspace. DM Sans and Instrument Serif ship from Fontsource under the SIL Open Font License. Preserve dependency license notices when redistributing packages. The [shadcn/ui MIT notice](shadcn-license.txt) covers the adapted Button. The lockfiles record third-party dependency versions.

## Supabase and OAuth

1. Create a Supabase project with Auth, the Data API, and Storage enabled. Apply `supabase/migrations/20261231083408_foundation.sql` through the Supabase CLI or your approved migration pipeline. Keep `ai_buddy_private` outside exposed Data API schemas. Verify that `course-materials` is private and that its storage limit can accommodate `MAX_UPLOAD_BYTES`.
2. Connect using a privileged PostgreSQL administration session and run `\password ai_buddy_api` in `psql`. Use a generated password kept in your secret store. Give FastAPI the connection URL for this dedicated role with `sslmode=require` for a hosted connection. With a Supabase session pooler, use its required `ai_buddy_api.<project-ref>` username. Set the storage key and publishable key separately.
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
