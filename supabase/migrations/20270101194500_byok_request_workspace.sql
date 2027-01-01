-- Preserve deployed tables and source IDs. New work is admitted by authenticated HTTP requests.
create table ai_buddy_private.ai_credentials (
  owner_id uuid not null references auth.users(id) on delete cascade,
  provider text not null check (provider in ('openai','anthropic','gemini')),
  model text not null check (char_length(model) between 1 and 100),
  key_version integer not null check (key_version > 0),
  nonce bytea not null check (octet_length(nonce) = 12),
  ciphertext bytea not null check (octet_length(ciphertext) between 20 and 1040),
  suffix text not null check (suffix ~ '^[A-Za-z0-9_-]{4}$'),
  validated_at timestamptz not null default now(),
  invalid boolean not null default false,
  primary key (owner_id, provider),
  unique (key_version, nonce)
);

create table ai_buddy_private.ai_defaults (
  owner_id uuid primary key,
  provider text not null,
  foreign key (owner_id, provider) references ai_buddy_private.ai_credentials on delete cascade
);

create table ai_buddy_private.chat_threads (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users(id) on delete cascade,
  title text not null check (char_length(btrim(title)) between 1 and 100),
  scope text not null check (scope in ('general','document','folder')),
  target_id uuid,
  check ((scope = 'general') = (target_id is null)),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (owner_id, id)
);
create index chat_threads_recent on ai_buddy_private.chat_threads (owner_id, updated_at desc, id);

create table ai_buddy_private.chat_turns (
  id uuid primary key,
  owner_id uuid not null,
  thread_id uuid not null,
  question text not null check (char_length(question) between 1 and 6000),
  answer text not null default '',
  provider text not null check (provider in ('openai','anthropic','gemini')),
  model text not null,
  language text not null check (language in ('en','ko')),
  status text not null default 'pending' check (status in ('pending','complete','failed','canceled')),
  error_code text,
  usage jsonb not null default '{}',
  sources jsonb not null default '[]',
  source_ids uuid[] not null default '{}',
  attachments uuid[] not null default '{}',
  allow_vision boolean not null default false,
  manifest jsonb,
  lease_id uuid,
  lease_until timestamptz,
  created_at timestamptz not null default now(),
  foreign key (owner_id, thread_id) references ai_buddy_private.chat_threads (owner_id, id) on delete cascade,
  check ((lease_id is null) = (lease_until is null))
);
create index chat_turns_thread on ai_buddy_private.chat_turns (owner_id, thread_id, created_at);
create index chat_turns_recent on ai_buddy_private.chat_turns (owner_id, created_at desc);
create index chat_turns_sources on ai_buddy_private.chat_turns using gin (source_ids);

create table ai_buddy_private.extraction_units (
  owner_id uuid not null,
  course_id uuid not null,
  material_id uuid not null,
  ordinal integer not null check (ordinal between 1 and 150),
  blocks jsonb not null,
  warnings text[] not null,
  primary key (material_id, ordinal),
  foreign key (owner_id, course_id, material_id) references public.materials (owner_id, course_id, id) on delete cascade
);

do $$
declare tab text;
begin
  foreach tab in array array['ai_credentials','ai_defaults','chat_threads','chat_turns','extraction_units'] loop
    execute format('alter table ai_buddy_private.%I enable row level security', tab);
    execute format('revoke all on ai_buddy_private.%I from public, anon, authenticated', tab);
    execute format('grant select, insert, update, delete on ai_buddy_private.%I to ai_buddy_api', tab);
    execute format(
      'create policy api_owner on ai_buddy_private.%I for all to ai_buddy_api
       using (owner_id = (select nullif(current_setting(''ai_buddy.owner_id'', true), '''')::uuid))
       with check (owner_id = (select nullif(current_setting(''ai_buddy.owner_id'', true), '''')::uuid))', tab);
  end loop;
end $$;
grant insert on ai_buddy_private.document_revisions, ai_buddy_private.document_chunks to ai_buddy_api;

-- Reset interrupted legacy leases without deleting the job or its completed data.
update ai_buddy_private.knowledge_jobs
  set phase = 'queued', lease_token = null, lease_until = null, heartbeat_at = null
  where phase in ('parsing','indexing');
update ai_buddy_private.explanation_units
  set status = 'queued', lease_id = null, lease_until = null
  where status = 'working';
alter table ai_buddy_private.explanation_jobs drop constraint explanation_jobs_provider_check;
alter table ai_buddy_private.explanation_jobs add constraint explanation_jobs_provider_check
  check (provider in ('openai','anthropic','gemini','offline'));
grant update (result, input_tokens, output_tokens, generated_model, error_code) on ai_buddy_private.explanation_units to ai_buddy_api;

-- Folder removal preserves the original course IDs needed by moved-out files,
-- notes, practice history, and study plans.
alter table public.courses add column library_removed boolean not null default false,
  add column removal_root uuid;
alter table public.materials add column removal_root uuid;
create index materials_removal_root on public.materials (owner_id, removal_root) where removal_root is not null;
grant update (library_removed, removal_root) on public.courses to ai_buddy_api;
grant update (removal_root) on public.materials to ai_buddy_api;

create or replace function ai_buddy_private.visible_library_folders() returns setof uuid
language sql stable set search_path = '' as $$
  with recursive tree as (
    select c.id from public.courses c where c.parent_id is null
      and c.status = 'active' and c.trashed_at is null and not c.library_removed
    union all
    select c.id from public.courses c join tree on tree.id = c.parent_id
      where c.status = 'active' and c.trashed_at is null and not c.library_removed
  )
  select id from tree;
$$;

-- Storage may finish an HTTP upload after the API caller disconnects. Take a
-- row lock at publication so an upload can never publish after its tombstone.
create function ai_buddy_private.guard_material_object() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.bucket_id = 'course-materials' then
    perform 1 from public.materials m
      where m.object_key = new.name and m.status in ('uploading','failed','uploaded')
      for share;
    if not found then
      raise check_violation using message = 'Material upload reservation is closed';
    end if;
  end if;
  return new;
end;
$$;
revoke all on function ai_buddy_private.guard_material_object() from public, anon, authenticated;
create trigger lockin_guard_material_object before insert or update of name, bucket_id on storage.objects
for each row execute function ai_buddy_private.guard_material_object();

-- Keep messages as user history, but immediately remove source excerpts and
-- invalidate unfinished work. Detached historical replies are excluded from prompts.
create function ai_buddy_private.detach_chat_material() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.status = 'deleting' and old.status <> 'deleting' then
    update ai_buddy_private.chat_turns t set
      sources = coalesce((select jsonb_agg(s) from jsonb_array_elements(t.sources) s
        where s->>'material_id' is distinct from new.id::text), '[]'::jsonb),
      manifest = case when t.status = 'pending' then null else t.manifest end,
      status = case when t.status = 'pending' then 'failed' else t.status end,
      error_code = 'source_removed', lease_id = null, lease_until = null
    where t.owner_id = new.owner_id and (t.source_ids @> array[new.id] or new.id = any(t.attachments));
  end if;
  return new;
end;
$$;
revoke all on function ai_buddy_private.detach_chat_material() from public, anon, authenticated;
create trigger lockin_detach_chat_material after update of status on public.materials
for each row execute function ai_buddy_private.detach_chat_material();

-- The old runtime must be stopped before this migration. Retain legacy cleanup
-- records for the explicit reconciliation command and disable old role login.
alter role ai_buddy_worker nologin;

alter table ai_buddy_private.knowledge_jobs add column total_units integer check (total_units between 1 and 60);
grant update (total_units) on ai_buddy_private.knowledge_jobs to ai_buddy_api;
grant delete on ai_buddy_private.document_revisions, ai_buddy_private.knowledge_jobs,
  ai_buddy_private.explanation_jobs to ai_buddy_api;

create function ai_buddy_private.purge_material_derivatives() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.status = 'deleting' and old.status <> 'deleting' then
    delete from ai_buddy_private.extraction_units where material_id = new.id;
    delete from ai_buddy_private.document_revisions where material_id = new.id;
    delete from ai_buddy_private.knowledge_jobs where material_id = new.id;
    delete from ai_buddy_private.explanation_jobs where material_id = new.id;
  end if;
  return new;
end;
$$;
revoke all on function ai_buddy_private.purge_material_derivatives() from public, anon, authenticated;
create trigger lockin_purge_material_derivatives after update of status on public.materials
for each row execute function ai_buddy_private.purge_material_derivatives();

alter table ai_buddy_private.learning_jobs add column byok_provider text
  check (byok_provider in ('openai','anthropic','gemini')), add column byok_model text,
  add constraint learning_byok_selection check ((byok_provider is null) = (byok_model is null));
grant insert (byok_provider, byok_model) on ai_buddy_private.learning_jobs to ai_buddy_api;
