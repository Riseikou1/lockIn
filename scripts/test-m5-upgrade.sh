#!/usr/bin/env bash
set -euo pipefail
db="lockin_m5_upgrade_${BASHPID}"
admin_url="${LOCKIN_TEST_ADMIN_URL:?Set the disposable localhost PostgreSQL administration URL}"
admin="$(python3 - "$admin_url" <<'PYTHON'
import sys
from urllib.parse import urlsplit, urlunsplit
url = urlsplit(sys.argv[1])
if url.scheme not in {"postgresql", "postgres"} or url.hostname not in {"127.0.0.1", "localhost", "::1"}:
    raise SystemExit("Migration tests require a disposable loopback database.")
print(urlunsplit((url.scheme, url.netloc, "", "", "")))
PYTHON
)"
cd "$(dirname "$0")/.."
psql=(psql -X -q -v ON_ERROR_STOP=1)
"${psql[@]}" -d "$admin/postgres" -c "create database $db template template0"
trap '"${psql[@]}" -d "$admin/postgres" -c "drop database $db" >/dev/null' EXIT
target="$admin/$db"
"${psql[@]}" -d "$target" <<'SQL'
create schema auth;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as 'select null::uuid';
create schema storage;
create table storage.buckets (id text primary key, name text, public boolean, file_size_limit int, allowed_mime_types text[]);
create table storage.objects (bucket_id text, name text);
alter table storage.objects enable row level security;
SQL
for migration in supabase/migrations/*.sql; do
  [[ "$migration" < "supabase/migrations/20270101194500_byok_request_workspace.sql" ]] || continue
  "${psql[@]}" -d "$target" -1 -f "$migration" >/dev/null
done
"${psql[@]}" -d "$target" <<'SQL'
insert into auth.users values ('11111111-1111-4111-8111-111111111111');
insert into public.courses (owner_id,id,title,trashed_at)
values ('11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222','Retained course',now());
insert into public.materials (owner_id,course_id,id,request_id,display_name,extension,media_type,size_bytes,content_sha256,status)
values ('11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222',
'33333333-3333-4333-8333-333333333333',gen_random_uuid(),'Retained.txt','txt','text/plain',10,repeat('a',64),'uploaded');
insert into ai_buddy_private.knowledge_jobs (owner_id,course_id,material_id,phase,lease_token,lease_until)
values ('11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222',
 '33333333-3333-4333-8333-333333333333','parsing',gen_random_uuid(),now() + interval '1 minute')
on conflict (material_id) do update set phase = 'parsing', lease_token = excluded.lease_token, lease_until = excluded.lease_until;
insert into ai_buddy_private.learning_notes (owner_id,course_id,title,document)
values ('11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222','Retained note','{"type":"doc","content":[]}');
insert into ai_buddy_private.storage_cleanup (object_key)
values ('11111111-1111-4111-8111-111111111111/22222222-2222-4222-8222-222222222222/44444444-4444-4444-8444-444444444444');
SQL
for migration in supabase/migrations/*.sql; do
  [[ "$migration" < "supabase/migrations/20270101194500_byok_request_workspace.sql" ]] && continue
  "${psql[@]}" -d "$target" -1 -f "$migration"
done
"${psql[@]}" -d "$target" <<'SQL'
do $$ begin
  assert (select title from public.courses) = 'Retained course';
  assert (select trashed_at is not null and not library_removed from public.courses);
  assert (select display_name from public.materials) = 'Retained.txt';
  assert (select phase = 'queued' and lease_token is null from ai_buddy_private.knowledge_jobs);
  assert (select title from ai_buddy_private.learning_notes) = 'Retained note';
  assert (select count(*) from ai_buddy_private.storage_cleanup) = 1;
  assert not has_table_privilege('authenticated','ai_buddy_private.ai_credentials','SELECT');
  assert not has_table_privilege('anon','ai_buddy_private.chat_turns','SELECT');
  assert not has_table_privilege('authenticated','ai_buddy_private.billing_subscriptions','SELECT');
  assert (select relrowsecurity from pg_class where oid='ai_buddy_private.billing_ai_usage'::regclass);
end $$;
SQL
printf 'Workspace upgrade preserved legacy data, released worker leases, and kept billing tables private.\n'
