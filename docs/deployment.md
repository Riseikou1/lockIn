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

`SUPABASE_STORAGE_KEY` must be the project's server secret (`sb_secret_…`) or legacy `service_role` key. Opaque secret keys go in `apikey` only; legacy JWT keys also use a matching Bearer header. When diagnosing hosted upload errors, compare this Render value with the working server-only local setting; do not use the browser publishable key here. Storage failures log the HTTP status and provider request ID without key values or response bodies.

Uploads check access to the private bucket before reserving a file, caching successful checks for 60 seconds. A missing bucket or rejected server credential stops the request before another failed file record is created. `Invalid Compact JWS` can mean an opaque key was sent as a JWT; `401 Invalid API key` from the Auth admin endpoint independently confirms that the project does not accept the supplied credential. Set the actual project's secret key separately in Render; changing local `.env` does not update Render, even when the local frontend is configured to call the hosted API.

Run `uv run --directory apps/api --locked python -m ai_buddy.check_storage` to check credentials and the private upload bucket without uploading files, modifying data, or printing secrets. Run it locally for `.env`, or in the Render service shell to test the deployed environment. Exit status is zero only when both checks pass.

Failed uploads use a separate discard endpoint: it removes the failed reservation and queues a durable Storage recheck in one transaction. The file-ID deletion endpoint also supports failed/interrupted uploads and already-confirmed pending deletions left by older clients. These records disappear without waiting for Storage. Cleanup runs after the response, and the API checks due records every 30 seconds. Failed cleanup is retried automatically; no extra service or migration is required. Existing uploaded files keep their deletion confirmation and access-revocation behavior.

### Provider profiles and navigation

The account menu and Settings show the signed-in provider's name and shared profile photo. Linked accounts use their most recently signed-in identity. Accounts without a photo or shared email fall back to initials and the provider name. Profile metadata is presentation data and is never used for authorization.

For Kakao photos, enable **Profile image** (`profile_image`) in the Kakao application's consent items and allow that scope in the existing Supabase custom OIDC provider. Then set `NEXT_PUBLIC_KAKAO_PROFILE_IMAGE=true` in Vercel, rebuild the frontend, and sign in with Kakao again to grant consent. Keep this flag off until the scope is configured so existing Kakao sign-in keeps working. The frontend recognizes both standard OIDC `picture` and Kakao profile fields.

Protected frontend routes use Supabase `getClaims()` for verified sessions. Your hosted project's asymmetric signing key permits cached verification instead of a remote user lookup on each navigation. The API still validates access independently. Navigation lists have a bounded, account-scoped 30-second browser memory cache, cleared after mutations and on sign-out; editable note bodies, quiz answers, AI credentials, and processing state are not cached. These changes do not remove Render cold starts or the latency between the user, API, and database.

Remove obsolete environment variables at the authorized cutover:

- `WORKER_DATABASE_URL`, `WORKER_STORAGE_KEY`
- `KNOWLEDGE_PARSER_PYTHON`, `KNOWLEDGE_PARSER_SCRIPT`, `KNOWLEDGE_SCRATCH_DIR`, `KNOWLEDGE_MODEL_CACHE`, `KNOWLEDGE_OCR_LANGUAGES`, `KNOWLEDGE_CPU_THREADS`, `KNOWLEDGE_PARSER_MEMORY_MIB`, `KNOWLEDGE_PARSE_TIMEOUT`, `KNOWLEDGE_MAX_PAGES`, `KNOWLEDGE_CHUNK_TOKENS`, `KNOWLEDGE_CHUNK_OVERLAP`, and `TESSDATA_PREFIX`
- `KNOWLEDGE_PROVIDER`, `KNOWLEDGE_PARSE_ONLY`, `KNOWLEDGE_CHAT_MODEL`, `KNOWLEDGE_EMBEDDING_MODEL`, `KNOWLEDGE_TOP_K`, `KNOWLEDGE_CONTEXT_BYTES`, `KNOWLEDGE_TURNS_PER_HOUR`
- The `python -m ai_buddy.maintenance` Render cron command, the worker start command, and their service-specific caches and environment groups after cutover verification

### Future encryption rotation

Deploy the new key in `BYOK_ENCRYPTION_KEY` with an incremented `BYOK_KEY_VERSION`. Retain each previous secret in the server-only JSON `BYOK_PREVIOUS_KEYS`, keyed by its version such as `{"1":"<old-key>"}`. Old connections remain readable. A replaced connection is saved with the active version. An administrator can count surviving versions using `select key_version, count(*) from ai_buddy_private.ai_credentials group by key_version;`. Retire previous secrets only after no active rows need them and after accounting for your restore policy.

## Dodo monthly subscriptions

The server is configured for product `pdt_0NvOv6FBRVyuZHSuY31Oy`. Product selection, quantity, account binding, and return URLs are supplied by the server. Dodo's hosted checkout collects payment details; LockIn does not collect card information. The configured product must have a recurring price with a payment frequency of **1 Month**. The subscription's total duration is a separate product setting: use Dodo's recommended long duration for renewal until cancellation, or a one-month total duration if it should expire after one paid month. The checkout disables free trials. [Dodo subscription guide](https://docs.dodopayments.com/developer-resources/subscription-integration-guide)

1. Apply `supabase/migrations/20270102055858_dodo_subscriptions.sql` through the approved migration pipeline before deploying billing-enabled API configuration. All six new tables stay in `ai_buddy_private`, with account-scoped RLS and no `anon` or `authenticated` grants. Do not add this schema to exposed Data API schemas.
2. Set these **Render server variables**, preserving the existing BYOK encryption secret:

   | Variable | Value |
   | --- | --- |
   | `OPENAI_API_KEY` | The owner's server-side OpenAI key already used in local `.env` |
   | `DODO_PAYMENTS_API_KEY` | API key from the matching Dodo test or live account |
   | `DODO_PAYMENTS_WEBHOOK_KEY` | Signing secret for this webhook endpoint |
   | `DODO_ENVIRONMENT` | `test_mode` first; `live_mode` for live checkout |
   | `DODO_PRODUCT_ID` | `pdt_0NvOv6FBRVyuZHSuY31Oy` (also the code default) |
   | `APP_SITE_URL` | `https://lockin-plum.vercel.app` (the exact frontend origin) |
   | `PRO_AI_MODEL` | Included model ID; defaults to `gpt-6.1-terra` |
   | `PRO_DAILY_REQUESTS` | Defaults to `100` per account per UTC day |
   | `PRO_DAILY_OUTPUT_TOKENS` | Defaults to `100000` per account per UTC day |
   | `PRO_MAX_OUTPUT_TOKENS` | Defaults to `8192` per provider call |
   | `PRO_MAX_INPUT_CHARS` | Defaults to `64000` per provider call |

   `DODO_API_KEY` and `DODO_WEBHOOK_SECRET` are accepted aliases. Test and live environments use separate keys and product catalogs. No payment or OpenAI secret belongs in Vercel `NEXT_PUBLIC_` variables. Checkout stays disabled until the Dodo API key, signing secret, and managed OpenAI key are configured. Subscription management and webhook processing continue if the OpenAI key is temporarily unavailable.
3. In Dodo, add webhook URL `https://lockin-pptb.onrender.com/v1/billing/webhook` and subscribe to subscription, payment, refund, and dispute events. Add the signing secret to Render. The API verifies the raw request signature and timestamp using the official Dodo SDK and Standard Webhooks, then reads the current subscription and successful payments from Dodo. [Webhook setup](https://docs.dodopayments.com/developer-resources/webhooks)
4. Deploy the API and frontend. Complete a test checkout with Dodo's test payment methods, confirm Pro activation and managed AI using a dedicated authorized test key, then verify cancellation and failed renewal behavior. To enable live billing, switch the server environment and keys to `live_mode` and use the live product ID. The test suite uses mocks; it never charges a card or invokes the real owner OpenAI key.

Only successful, positive-value payments with a matching subscription service period grant access. A redirect or query string never grants Pro. The webhook checks a persisted checkout nonce and account ID, deduplicates events, serializes provider refreshes, and reads current provider state so delayed events cannot restore cancelled access. Full refunds and unresolved/lost disputes remove the affected payment's entitlement; partial refunds retain it. Cancellation scheduled for period end preserves the verified paid period. Failed renewals never extend it. [Subscription webhook fields](https://docs.dodopayments.com/developer-resources/webhooks/intents/subscription)

Every managed provider call reserves its maximum output allowance atomically before the owner's key can be used. Confirmed usage refunds unused output tokens; interrupted or unreported usage keeps the reservation. The call count and output limits survive restarts and apply across all API workers. Chat, notes, quizzes, flashcards, and explanations share these limits. Pro supports only the server-configured model. Users can explicitly switch to their own provider keys, whose billing and model choices remain separate. These allowances cap requests/output, not a guaranteed monetary spend; review provider costs before choosing production limits.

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
