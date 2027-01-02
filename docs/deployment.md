# Milestone 5 deployment checklist

Run the hosted steps only with owner authorization. The upgrade reuses the existing Vercel project, FastAPI Render web service, and Supabase project.

## Owner checklist

1. Take and verify a Supabase backup. Inventory pending jobs, existing Trash folders, and Storage cleanup rows. Pause the legacy worker and scheduled maintenance entry point before the migration so old code cannot claim work during cutover.
2. Confirm the Supabase Session pooler URL uses the `ai_buddy_api.<project-ref>` username, the project's actual pooler host, `/postgres`, and `sslmode=require`. The prior M4 report recorded `EAUTHQUERY` when the username was incorrectly configured as `ai_buddy_api.postgres`. Set or rotate the API role's password in a privileged PostgreSQL session with `\password ai_buddy_api` and URL-encode it in the connection URL. [Supabase connection formats](https://supabase.com/docs/guides/database/connecting-to-postgres)
3. Apply pending files in `supabase/migrations/` in timestamp order through the approved pipeline. Keep `ai_buddy_private` out of the Supabase Data API exposed schemas. Verify `course-materials` is a private bucket and that its configured size limit accommodates the API upload limit. The M5 migrations retain legacy job and cleanup records and disable new logins under the old worker role.
4. Generate a new encryption key in a trusted shell. Set the printed value as the Render secret `BYOK_ENCRYPTION_KEY` and record it in the owner's secret manager. Keep the same key across deploys.

   ```sh
   python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())'
   ```

5. Deploy the Dockerfile in `apps/api` as the existing Render **web service**. Use `apps/api` as the build context, bind to Render's `PORT`, and configure `/readyz` as the health check. Keep the exact production frontend origin in `ALLOWED_ORIGINS`. [Render Docker](https://render.com/docs/docker), [Render web services](https://render.com/docs/web-services)
6. Deploy the Vercel frontend with root directory `apps/web`, workspace files outside the root included, and Node 22. Configure the four `NEXT_PUBLIC_` URLs and publishable key settings below before building. [Vercel monorepos](https://vercel.com/docs/monorepos)
7. In Supabase Auth, verify the Site URL is the exact production frontend origin and the Redirect URLs include its exact `/auth/callback` path. Keep the existing Google provider and custom Kakao OIDC provider `custom:kakao`. Google and Kakao each use the Supabase provider callback URL registered in their developer consoles. Preserve Kakao's `profile_nickname` scope and the project setting for accounts that do not share an email. [Supabase Google](https://supabase.com/docs/guides/auth/social-login/auth-google), [Supabase Kakao](https://supabase.com/docs/guides/auth/social-login/auth-kakao)
8. Verify `/healthz` and `/readyz` over HTTPS. With dedicated test accounts, exercise Google and Kakao consent and callback, upload and extract a harmless file, save and remove a BYOK credential, verify streamed chat and reload, and confirm permanent Storage deletion. Only perform a live inference smoke test with an explicitly authorized test key.
9. Run the read-only reconciliation inventory below. Complete approved pending deletions and legacy rechecks. Remove the old Render worker, cron schedule, and parser service from the deployment after the single-service release has passed those checks.

## Environment variables

| Host | Required | Optional |
| --- | --- | --- |
| Vercel | `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_KEY`, `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SITE_URL` | `NEXT_PUBLIC_LOCAL_EMAIL_AUTH` defaults to off and only works on loopback |
| Render | `SUPABASE_URL`, `SUPABASE_PUBLIC_KEY`, `SUPABASE_STORAGE_KEY`, `DATABASE_URL`, `ALLOWED_ORIGINS`, `BYOK_ENCRYPTION_KEY` | `PORT` supplied by Render, `MAX_UPLOAD_BYTES`, `DOWNLOAD_TTL_SECONDS`, `BYOK_KEY_VERSION`, `BYOK_PREVIOUS_KEYS` |

`ALLOWED_ORIGINS` is a JSON array such as `["https://study.example.com"]`. Only the Supabase publishable key belongs in the browser environment. Keep the API role URL, Storage secret, and BYOK encryption key exclusively on the server.

`SUPABASE_STORAGE_KEY` must be the project's server secret (`sb_secret_…`) or legacy `service_role` key. The API sends it in both the `apikey` and matching Bearer headers for Storage object operations. When diagnosing hosted upload errors, compare this Render value with the working server-only local setting; do not use the browser publishable key here. Storage failures log the HTTP status and provider request ID without key values or response bodies.

Failed uploads use a separate discard endpoint: it removes the failed reservation and queues a durable Storage recheck in one transaction. Cleanup runs after the response, and the API checks due records every 30 seconds. Failed cleanup is retried automatically; no extra service or migration is required. Existing uploaded files keep their deletion confirmation and access-revocation behavior.

### Provider profiles and navigation

The account menu and Settings show the signed-in provider's name and shared profile photo. Linked accounts use their most recently signed-in identity. Accounts without a photo or shared email fall back to initials and the provider name. Profile metadata is presentation data and is never used for authorization.

For Kakao photos, enable **Profile image** (`profile_image`) in the Kakao application's consent items and allow that scope in the existing Supabase custom OIDC provider. Then set `NEXT_PUBLIC_KAKAO_PROFILE_IMAGE=true` in Vercel, rebuild the frontend, and sign in with Kakao again to grant consent. Keep this flag off until the scope is configured so existing Kakao sign-in keeps working. The frontend recognizes both standard OIDC `picture` and Kakao profile fields.

Protected frontend routes use Supabase `getClaims()` for verified sessions. Your hosted project's asymmetric signing key permits cached verification instead of a remote user lookup on each navigation. The API still validates access independently. Navigation lists have a bounded, account-scoped 30-second browser memory cache, cleared after mutations and on sign-out; editable note bodies, quiz answers, AI credentials, and processing state are not cached. These changes do not remove Render cold starts or the latency between the user, API, and database.

Remove obsolete environment variables at the authorized cutover:

- `WORKER_DATABASE_URL`, `WORKER_STORAGE_KEY`
- `KNOWLEDGE_PARSER_PYTHON`, `KNOWLEDGE_PARSER_SCRIPT`, `KNOWLEDGE_SCRATCH_DIR`, `KNOWLEDGE_MODEL_CACHE`, `KNOWLEDGE_OCR_LANGUAGES`, `KNOWLEDGE_CPU_THREADS`, `KNOWLEDGE_PARSER_MEMORY_MIB`, `KNOWLEDGE_PARSE_TIMEOUT`, `KNOWLEDGE_MAX_PAGES`, `KNOWLEDGE_CHUNK_TOKENS`, `KNOWLEDGE_CHUNK_OVERLAP`, and `TESSDATA_PREFIX`
- `KNOWLEDGE_PROVIDER`, `KNOWLEDGE_PARSE_ONLY`, `OPENAI_API_KEY`, `KNOWLEDGE_CHAT_MODEL`, `KNOWLEDGE_EMBEDDING_MODEL`, `KNOWLEDGE_TOP_K`, `KNOWLEDGE_CONTEXT_BYTES`, `KNOWLEDGE_TURNS_PER_HOUR`
- The `python -m ai_buddy.maintenance` Render cron command, the worker start command, and their service-specific caches and environment groups after cutover verification

### Future encryption rotation

Deploy the new key in `BYOK_ENCRYPTION_KEY` with an incremented `BYOK_KEY_VERSION`. Retain each previous secret in the server-only JSON `BYOK_PREVIOUS_KEYS`, keyed by its version such as `{"1":"<old-key>"}`. Old connections remain readable. A replaced connection is saved with the active version. An administrator can count surviving versions using `select key_version, count(*) from ai_buddy_private.ai_credentials group by key_version;`. Retire previous secrets only after no active rows need them and after accounting for your restore policy.

## One-time reconciliation

Use a trusted operator machine with the normal API runtime variables and a separately supplied privileged `LOCKIN_RECONCILE_DATABASE_URL`. The variable is required only for this command. Verify which database it points to before proceeding.

```sh
uv run --directory apps/api --locked python -m ai_buddy.reconcile_m5
```

The default invocation prints counts and performs no mutations. It reports interrupted uploads/deletions, processing phases, legacy cleanup notices, and existing Trash folders. Users can retry an interrupted upload with the same file or permanently delete the pending entry. Users can resume document processing from the library and incomplete explanation batches from the document view. Saved outputs and previous revisions stay intact through the migration.

When the owner approves reconciliation, run bounded passes and repeat the read-only inventory:

```sh
uv run --directory apps/api --locked python -m ai_buddy.reconcile_m5 --apply
```

The command resumes already committed deletions and removes due late-write objects only if their validated addresses have no corresponding material. Future-dated rechecks stay recorded until eligible. Failed Storage calls leave their records available for another explicitly invoked pass. For a larger pending folder, each pass deletes a bounded portion.

Existing Trash stays hidden and preserved. Permanently purge it only after separate owner authorization and confirmation of the affected files:

```sh
uv run --directory apps/api --locked python -m ai_buddy.reconcile_m5 --apply --purge-legacy-trash
```

The file deletion workflow cannot remove copies retained by an AI provider, previously downloaded copies, or Supabase-managed backups. Historic signed URLs issued before deletion may remain usable until they expire or the original object is successfully removed. The current frontend uses authenticated content requests for viewing and download.
