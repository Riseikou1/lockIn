create schema if not exists extensions;
create extension if not exists vector with schema extensions;
set local search_path = pg_catalog, extensions, public;

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'ai_buddy_worker') then
    create role ai_buddy_worker login noinherit;
  end if;
end $$;
grant usage on schema public, extensions to ai_buddy_api, ai_buddy_worker;
grant usage on schema ai_buddy_private to ai_buddy_worker;

alter table public.materials
  add constraint materials_owned_id unique (owner_id, course_id, id),
  add column original_name text;
alter table public.materials disable trigger material_updated;
update public.materials set original_name = display_name;
alter table public.materials enable trigger material_updated;
alter table public.materials alter column original_name set not null;

create function ai_buddy_private.set_original_name() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.original_name = new.display_name;
  return new;
end;
$$;
revoke all on function ai_buddy_private.set_original_name() from public;
create trigger material_original_name before insert on public.materials
for each row execute function ai_buddy_private.set_original_name();

create table ai_buddy_private.knowledge_preferences (
  owner_id uuid not null,
  course_id uuid not null,
  allow_openai boolean not null default false,
  primary key (owner_id, course_id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade
);

create table ai_buddy_private.knowledge_jobs (
  owner_id uuid not null,
  course_id uuid not null,
  material_id uuid primary key,
  generation uuid not null default gen_random_uuid(),
  processing_version text not null default '1',
  phase text not null default 'queued'
    check (phase in ('queued','parsing','indexing','ready','partial','failed','canceled')),
  attempts smallint not null default 0 check (attempts between 0 and 3),
  error_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  available_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  lease_token uuid,
  lease_until timestamptz,
  heartbeat_at timestamptz,
  check ((phase in ('parsing', 'indexing')) = (lease_token is not null and lease_until is not null)),
  foreign key (owner_id, course_id, material_id)
    references public.materials (owner_id, course_id, id) on delete cascade
);
create index knowledge_jobs_course on ai_buddy_private.knowledge_jobs (owner_id, course_id);
create index knowledge_jobs_due on ai_buddy_private.knowledge_jobs (available_at, material_id) where phase = 'queued';
create index knowledge_jobs_expired on ai_buddy_private.knowledge_jobs (lease_until, material_id)
  where phase in ('parsing','indexing');

create table ai_buddy_private.document_revisions (
  id uuid primary key,
  owner_id uuid not null,
  course_id uuid not null,
  material_id uuid not null unique,
  parser_config jsonb not null,
  chunker_config jsonb not null,
  embedding_model text,
  embedding_dimension smallint check (embedding_dimension = 1536),
  warnings text[] not null,
  markdown text not null,
  blocks jsonb not null,
  parse_ms integer not null check (parse_ms >= 0),
  index_ms integer not null check (index_ms >= 0),
  published_at timestamptz not null default now(),
  check ((embedding_model is null) = (embedding_dimension is null)),
  unique (owner_id, course_id, material_id, id),
  foreign key (owner_id, course_id, material_id)
    references public.materials (owner_id, course_id, id) on delete cascade
);
create index document_revisions_course on ai_buddy_private.document_revisions (owner_id, course_id, embedding_model);

create table ai_buddy_private.document_chunks (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  material_id uuid not null,
  revision_id uuid not null,
  ordinal integer not null check (ordinal >= 0),
  locator jsonb not null,
  content text not null,
  checksum text not null check (checksum ~ '^[a-f0-9]{64}$'),
  token_count integer not null check (token_count > 0),
  embedding vector(1536),
  unique (revision_id, ordinal),
  foreign key (owner_id, course_id, material_id, revision_id)
    references ai_buddy_private.document_revisions (owner_id, course_id, material_id, id) on delete cascade
);
create index document_chunks_course on ai_buddy_private.document_chunks (owner_id, course_id, material_id, revision_id);

create table ai_buddy_private.tutor_conversations (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  title text not null,
  source_ids uuid[],
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade
);
create index tutor_conversations_course on ai_buddy_private.tutor_conversations (owner_id, course_id, updated_at desc, id);

-- A turn stores the student message and the assistant message lifecycle together.
create table ai_buddy_private.tutor_turns (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  conversation_id uuid not null,
  request_id uuid not null,
  question text not null,
  mode text not null check (mode in ('explain','guide')),
  source_ids uuid[],
  status text not null default 'pending'
    check (status in ('pending','complete','insufficient','failed','canceled','source_removed')),
  answer text,
  error_code text,
  model text,
  input_tokens integer check (input_tokens >= 0),
  output_tokens integer check (output_tokens >= 0),
  elapsed_ms integer check (elapsed_ms >= 0),
  created_at timestamptz not null default now(),
  deadline timestamptz not null,
  finished_at timestamptz,
  unique (owner_id, course_id, id),
  unique (conversation_id, request_id),
  foreign key (owner_id, course_id, conversation_id)
    references ai_buddy_private.tutor_conversations (owner_id, course_id, id) on delete cascade
);
create index tutor_turns_thread on ai_buddy_private.tutor_turns (owner_id, course_id, conversation_id, created_at desc, id);
create unique index tutor_one_pending on ai_buddy_private.tutor_turns (owner_id) where status = 'pending';

create table ai_buddy_private.tutor_citations (
  owner_id uuid not null,
  course_id uuid not null,
  turn_id uuid not null,
  material_id uuid not null,
  chunk_id uuid not null,
  revision_id uuid not null,
  ordinal smallint not null check (ordinal >= 0),
  quote_start integer not null check (quote_start >= 0),
  quote_length integer not null check (quote_length between 8 and 320),
  primary key (turn_id, ordinal),
  foreign key (owner_id, course_id, turn_id)
    references ai_buddy_private.tutor_turns (owner_id, course_id, id) on delete cascade,
  foreign key (owner_id, course_id, material_id)
    references public.materials (owner_id, course_id, id) on delete cascade
);
create index tutor_citations_material on ai_buddy_private.tutor_citations (owner_id, course_id, material_id);

create table ai_buddy_private.embedding_budget (
  owner_id uuid not null references auth.users(id) on delete cascade,
  usage_day date not null,
  charged_bytes integer not null check (charged_bytes between 1 and 1500000),
  submissions smallint not null check (submissions between 1 and 20),
  primary key (owner_id, usage_day)
);
alter table ai_buddy_private.embedding_budget enable row level security;
revoke all on ai_buddy_private.embedding_budget from public, anon, authenticated;

create table ai_buddy_private.tutor_rate (
  owner_id uuid not null references auth.users(id) on delete cascade,
  window_start timestamptz not null,
  requests smallint not null check (requests > 0),
  primary key (owner_id, window_start)
);

do $$
declare relation text;
begin
  foreach relation in array array['knowledge_preferences','knowledge_jobs','document_revisions','document_chunks',
                                  'tutor_conversations','tutor_turns','tutor_citations','tutor_rate'] loop
    execute format('alter table ai_buddy_private.%I enable row level security', relation);
    execute format('revoke all on ai_buddy_private.%I from public, anon, authenticated', relation);
    execute format($policy$create policy api_owner on ai_buddy_private.%I for all to ai_buddy_api
      using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
      with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)$policy$, relation);
  end loop;
end
$$;

grant select, insert, update on ai_buddy_private.knowledge_preferences to ai_buddy_api;
grant select, insert, update on ai_buddy_private.knowledge_jobs to ai_buddy_api;
grant select on ai_buddy_private.document_revisions, ai_buddy_private.document_chunks to ai_buddy_api;
grant select, insert, update on ai_buddy_private.tutor_conversations, ai_buddy_private.tutor_turns to ai_buddy_api;
grant select, insert on ai_buddy_private.tutor_citations to ai_buddy_api;
grant select, insert, update, delete on ai_buddy_private.tutor_rate to ai_buddy_api;

-- Claim returns only a capability and tenant identity. Every scoped worker statement
-- checks that the capability still matches the same job and generation.
create function ai_buddy_private.claim_knowledge_job()
returns table (owner_id uuid, course_id uuid, material_id uuid, generation uuid, lease_token uuid)
language plpgsql security definer set search_path = '' as $$
begin
  with expired as (
    select j.material_id from ai_buddy_private.knowledge_jobs j
    where j.phase in ('parsing','indexing') and j.attempts >= 3 and j.lease_until <= clock_timestamp()
    order by j.lease_until limit 64 for update of j skip locked
  )
  update ai_buddy_private.knowledge_jobs j set phase = 'failed', error_code = 'lease_exhausted',
    lease_token = null, lease_until = null, updated_at = clock_timestamp(), finished_at = clock_timestamp()
    from expired e where j.material_id = e.material_id;

  return query with candidate as (
    select j.material_id from ai_buddy_private.knowledge_jobs j
    join public.materials m on (m.owner_id, m.course_id, m.id) = (j.owner_id, j.course_id, j.material_id)
    join public.courses c on (c.owner_id, c.id) = (j.owner_id, j.course_id)
    where j.attempts < 3 and j.processing_version = '1' and m.status = 'uploaded' and c.status = 'active'
      and ((j.phase = 'queued' and j.available_at <= clock_timestamp())
           or (j.phase in ('parsing','indexing') and j.lease_until <= clock_timestamp()))
    order by case when j.phase = 'queued' then j.available_at else j.lease_until end, j.material_id
    limit 1 for update of j skip locked
  )
  update ai_buddy_private.knowledge_jobs j set phase = 'parsing', attempts = j.attempts + 1,
    error_code = null, lease_token = gen_random_uuid(), lease_until = clock_timestamp() + interval '45 seconds',
    heartbeat_at = clock_timestamp(), updated_at = clock_timestamp(), started_at = clock_timestamp()
    from candidate where j.material_id = candidate.material_id
    returning j.owner_id, j.course_id, j.material_id, j.generation, j.lease_token;
end;
$$;

-- This is used immediately before Storage reads and provider calls, and with locks
-- during publication. The locked variant follows the API lock order.
create function ai_buddy_private.knowledge_job_source(lock_source boolean)
returns table (object_key text, extension text, size_bytes integer, content_sha256 text, allow_openai boolean)
language plpgsql security definer set search_path = '' as $$
declare
  tenant uuid := nullif(current_setting('ai_buddy.owner_id', true), '')::uuid;
  source uuid := nullif(current_setting('ai_buddy.material_id', true), '')::uuid;
  lease uuid := nullif(current_setting('ai_buddy.lease_token', true), '')::uuid;
  version uuid := nullif(current_setting('ai_buddy.generation', true), '')::uuid;
  course uuid;
begin
  if lock_source then
    select j.course_id into course from ai_buddy_private.knowledge_jobs j
      where j.owner_id = tenant and j.material_id = source and j.lease_token = lease and j.generation = version;
    perform 1 from public.courses c where c.id = course and c.owner_id = tenant and c.status = 'active' for share;
    if not found then return; end if;
    perform 1 from public.materials m where m.id = source and m.owner_id = tenant and m.status = 'uploaded' for share;
    if not found then return; end if;
    perform 1 from ai_buddy_private.knowledge_jobs j where j.material_id = source and j.owner_id = tenant
      and j.lease_token = lease and j.generation = version and j.lease_until > clock_timestamp() for update;
    if not found then return; end if;
  end if;
  return query select m.object_key, m.extension, m.size_bytes, m.content_sha256, coalesce(p.allow_openai, false)
    from ai_buddy_private.knowledge_jobs j
    join public.materials m on (m.owner_id, m.course_id, m.id) = (j.owner_id, j.course_id, j.material_id)
    join public.courses c on (c.owner_id, c.id) = (m.owner_id, m.course_id)
    left join ai_buddy_private.knowledge_preferences p on (p.owner_id, p.course_id) = (m.owner_id, m.course_id)
    where j.owner_id = tenant and j.material_id = source and j.lease_token = lease and j.generation = version
      and j.lease_until > clock_timestamp() and m.status = 'uploaded' and c.status = 'active';
end;
$$;

-- Each external indexing attempt reserves its full UTF-8 input bound, including
-- one possible HTTP retry per batch. Charge attempts even when the provider fails.
create function ai_buddy_private.reserve_embedding_budget(input_bound integer)
returns boolean language plpgsql security definer set search_path = '' as $$
declare
  tenant uuid := nullif(current_setting('ai_buddy.owner_id', true), '')::uuid;
  utc_day date := (clock_timestamp() at time zone 'UTC')::date;
  reserved boolean;
begin
  if input_bound is null or input_bound not between 1 and 1500000 or not exists (
      select 1 from ai_buddy_private.knowledge_job_source(false) s where s.allow_openai
  ) then return false; end if;
  insert into ai_buddy_private.embedding_budget (owner_id, usage_day, charged_bytes, submissions)
    values (tenant, utc_day, input_bound, 1)
    on conflict (owner_id, usage_day) do update
    set charged_bytes = embedding_budget.charged_bytes + excluded.charged_bytes,
        submissions = embedding_budget.submissions + 1
    where embedding_budget.charged_bytes + excluded.charged_bytes <= 1500000
      and embedding_budget.submissions < 20;
  reserved := found;
  delete from ai_buddy_private.embedding_budget
    where owner_id = tenant and usage_day < utc_day - 7;
  return reserved;
end;
$$;
revoke all on function ai_buddy_private.reserve_embedding_budget(integer) from public, anon, authenticated;
grant execute on function ai_buddy_private.reserve_embedding_budget(integer) to ai_buddy_worker;

create function ai_buddy_private.backfill_knowledge_jobs(batch_size integer) returns integer
language plpgsql security definer set search_path = '' as $$
declare queued integer;
begin
  if batch_size is null or batch_size not between 1 and 500 then
    raise exception 'batch size must be between 1 and 500';
  end if;
  insert into ai_buddy_private.knowledge_jobs (owner_id, course_id, material_id)
    select m.owner_id, m.course_id, m.id from public.materials m join public.courses c
      on (c.owner_id, c.id) = (m.owner_id, m.course_id)
    where m.status = 'uploaded' and c.status = 'active'
      and not exists (select 1 from ai_buddy_private.knowledge_jobs j where j.material_id = m.id)
    order by m.created_at, m.id limit batch_size for share of m skip locked
    on conflict (material_id) do nothing;
  get diagnostics queued = row_count;
  return queued;
end;
$$;
revoke all on function ai_buddy_private.claim_knowledge_job(), ai_buddy_private.knowledge_job_source(boolean),
  ai_buddy_private.backfill_knowledge_jobs(integer) from public, anon, authenticated;
grant execute on function ai_buddy_private.claim_knowledge_job(), ai_buddy_private.knowledge_job_source(boolean),
  ai_buddy_private.backfill_knowledge_jobs(integer) to ai_buddy_worker;

-- Finalization clears the capability. PostgreSQL applies the SELECT policy
-- to the new row during UPDATE, so the leased role cannot clear it directly.
create function ai_buddy_private.finish_knowledge_attempt(result_phase text, result_error text, retryable boolean)
returns boolean language plpgsql security definer set search_path = '' as $$
begin
  if result_phase not in ('ready', 'partial', 'failed') then
    raise exception 'invalid worker result';
  end if;
  update ai_buddy_private.knowledge_jobs j set
    phase = case when result_phase = 'failed' and retryable and j.attempts < 3 then 'queued' else result_phase end,
    error_code = result_error,
    available_at = clock_timestamp() + j.attempts * interval '10 seconds',
    finished_at = case when result_phase = 'failed' and retryable and j.attempts < 3 then null else clock_timestamp() end,
    lease_token = null, lease_until = null, updated_at = clock_timestamp()
    where j.owner_id = nullif(current_setting('ai_buddy.owner_id', true), '')::uuid
      and j.material_id = nullif(current_setting('ai_buddy.material_id', true), '')::uuid
      and j.lease_token = nullif(current_setting('ai_buddy.lease_token', true), '')::uuid
      and j.generation = nullif(current_setting('ai_buddy.generation', true), '')::uuid
      and j.lease_until > clock_timestamp();
  return found;
end;
$$;
revoke all on function ai_buddy_private.finish_knowledge_attempt(text,text,boolean) from public, anon, authenticated;
grant execute on function ai_buddy_private.finish_knowledge_attempt(text,text,boolean) to ai_buddy_worker;

grant select on ai_buddy_private.knowledge_jobs to ai_buddy_worker;
grant update (phase, lease_until, heartbeat_at, updated_at)
  on ai_buddy_private.knowledge_jobs to ai_buddy_worker;
create policy worker_lease_read on ai_buddy_private.knowledge_jobs for select to ai_buddy_worker
  using (owner_id = (select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid)
    and material_id = (select nullif(current_setting('ai_buddy.material_id', true), '')::uuid)
    and generation = (select nullif(current_setting('ai_buddy.generation', true), '')::uuid)
    and lease_token = (select nullif(current_setting('ai_buddy.lease_token', true), '')::uuid)
    and lease_until > clock_timestamp());
create policy worker_lease_update on ai_buddy_private.knowledge_jobs for update to ai_buddy_worker
  using (true)
  with check (owner_id = (select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid)
    and material_id = (select nullif(current_setting('ai_buddy.material_id', true), '')::uuid)
    and generation = (select nullif(current_setting('ai_buddy.generation', true), '')::uuid)
    and lease_token = (select nullif(current_setting('ai_buddy.lease_token', true), '')::uuid));

grant select, insert, delete on ai_buddy_private.document_revisions to ai_buddy_worker;
grant select, insert on ai_buddy_private.document_chunks to ai_buddy_worker;
create policy worker_revision_lease on ai_buddy_private.document_revisions for all to ai_buddy_worker
  using (material_id = (select j.material_id from ai_buddy_private.knowledge_jobs j))
  with check (material_id = (select j.material_id from ai_buddy_private.knowledge_jobs j)
    and id = (select j.generation from ai_buddy_private.knowledge_jobs j)
    and owner_id = (select j.owner_id from ai_buddy_private.knowledge_jobs j)
    and course_id = (select j.course_id from ai_buddy_private.knowledge_jobs j));
create policy worker_chunk_lease on ai_buddy_private.document_chunks for all to ai_buddy_worker
  using (material_id = (select j.material_id from ai_buddy_private.knowledge_jobs j))
  with check (material_id = (select j.material_id from ai_buddy_private.knowledge_jobs j)
    and revision_id = (select j.generation from ai_buddy_private.knowledge_jobs j)
    and owner_id = (select j.owner_id from ai_buddy_private.knowledge_jobs j)
    and course_id = (select j.course_id from ai_buddy_private.knowledge_jobs j));

-- The upload state and durable handoff commit together. Hiding a material also
-- removes its derived data immediately, even while the Storage cleanup is pending.
create function ai_buddy_private.material_knowledge_lifecycle() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.status = 'uploaded' and old.status is distinct from 'uploaded' then
    insert into ai_buddy_private.knowledge_jobs (owner_id, course_id, material_id)
      select new.owner_id, new.course_id, new.id from public.courses c
      where (c.owner_id, c.id, c.status) = (new.owner_id, new.course_id, 'active')
      on conflict (material_id) do nothing;
  elsif new.status = 'deleting' and old.status is distinct from 'deleting' then
    update ai_buddy_private.knowledge_jobs set phase = 'canceled', error_code = null,
      lease_token = null, lease_until = null, finished_at = now(), updated_at = now()
      where material_id = new.id;
    with affected as (
      update ai_buddy_private.tutor_turns t set status = 'source_removed', answer = null
        where exists (select 1 from ai_buddy_private.tutor_citations a
                      where a.turn_id = t.id and a.material_id = new.id)
        returning t.id
    )
    delete from ai_buddy_private.tutor_citations a using affected t where a.turn_id = t.id;
    delete from ai_buddy_private.document_revisions where material_id = new.id;
  end if;
  return new;
end;
$$;
revoke all on function ai_buddy_private.material_knowledge_lifecycle() from public;
create trigger material_knowledge_lifecycle after update of status on public.materials
for each row execute function ai_buddy_private.material_knowledge_lifecycle();
