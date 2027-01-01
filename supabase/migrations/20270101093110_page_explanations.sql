create table ai_buddy_private.explanation_jobs (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  material_id uuid not null,
  revision_id uuid not null,
  request_id uuid not null,
  options jsonb not null,
  provider text not null check (provider in ('openai', 'offline')),
  model text not null,
  version integer not null,
  consent_revision bigint,
  status text not null default 'active' check (status in ('active','paused','canceled')),
  warnings text[] not null,
  created_at timestamptz not null default now(),
  unique (owner_id, request_id),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id, material_id) references public.materials (owner_id, course_id, id) on delete cascade
);
create index explanation_jobs_material on ai_buddy_private.explanation_jobs (owner_id, material_id, created_at desc);

create table ai_buddy_private.explanation_units (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  job_id uuid not null,
  ordinal integer not null check (ordinal between 1 and 150),
  locator jsonb not null,
  input jsonb not null,
  truncated boolean not null,
  status text not null check (status in ('queued','working','ready','unavailable','failed','canceled')),
  result jsonb,
  attempts smallint not null default 0 check (attempts between 0 and 3),
  input_tokens integer not null default 0 check (input_tokens >= 0),
  output_tokens integer not null default 0 check (output_tokens >= 0),
  generated_model text,
  error_code text,
  available_at timestamptz not null default now(),
  lease_id uuid,
  lease_until timestamptz,
  check ((status = 'working') = (lease_id is not null and lease_until is not null)),
  unique (job_id, ordinal),
  foreign key (owner_id, course_id, job_id) references ai_buddy_private.explanation_jobs (owner_id, course_id, id) on delete cascade
);
create index explanation_units_pending on ai_buddy_private.explanation_units (available_at, id)
  where status in ('queued','working');

alter table ai_buddy_private.explanation_jobs enable row level security;
alter table ai_buddy_private.explanation_units enable row level security;
revoke all on ai_buddy_private.explanation_jobs, ai_buddy_private.explanation_units from public, anon, authenticated;
grant select, insert on ai_buddy_private.explanation_jobs, ai_buddy_private.explanation_units to ai_buddy_api;
grant update (status) on ai_buddy_private.explanation_jobs to ai_buddy_api;
grant update (status, lease_id, lease_until, available_at, attempts) on ai_buddy_private.explanation_units to ai_buddy_api;
create policy explanation_jobs_owner on ai_buddy_private.explanation_jobs for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);
create policy explanation_units_owner on ai_buddy_private.explanation_units for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);

create function ai_buddy_private.explanation_blocker(job ai_buddy_private.explanation_jobs)
returns text language sql stable set search_path = '' as $$
  select case
    when not exists (
      select 1 from ai_buddy_private.document_revisions r
      join public.materials m on (r.owner_id, r.course_id, r.material_id) = (m.owner_id, m.course_id, m.id)
      join public.courses c on (c.owner_id, c.id) = (r.owner_id, r.course_id)
      where (r.owner_id, r.course_id, r.material_id, r.id) = (job.owner_id, job.course_id, job.material_id, job.revision_id)
        and m.status = 'uploaded' and c.status = 'active'
    ) then 'sources_changed'
    when job.provider = 'openai' and not exists (
      select 1 from ai_buddy_private.knowledge_preferences p where (p.owner_id, p.course_id) = (job.owner_id, job.course_id)
        and p.allow_openai and p.consent_revision = job.consent_revision
    ) then 'external_consent_changed'
  end;
$$;

create function ai_buddy_private.claim_explanation(provider_name text, model_name text)
returns table(id uuid, lease_id uuid)
language plpgsql security definer set search_path = '' as $$
begin
  with stopped as (
    select u.id, coalesce(ai_buddy_private.explanation_blocker(j), 'explanation_retry_limit') as reason
    from ai_buddy_private.explanation_units u join ai_buddy_private.explanation_jobs j on j.id = u.job_id
    where j.status = 'active' and u.status in ('queued','working')
      and (u.lease_until is null or u.lease_until <= clock_timestamp())
      and (u.attempts >= 3 or ai_buddy_private.explanation_blocker(j) is not null)
    limit 32 for update of u skip locked
  )
  update ai_buddy_private.explanation_units u set status = 'failed', error_code = stopped.reason,
    lease_id = null, lease_until = null from stopped where u.id = stopped.id;

  return query
  with next_step as (
    select u.id from ai_buddy_private.explanation_units u join ai_buddy_private.explanation_jobs j on j.id = u.job_id
    where j.status = 'active' and u.status in ('queued','working')
      and j.provider = provider_name and j.model = model_name
      and u.attempts < 3 and u.available_at <= clock_timestamp()
      and (u.lease_until is null or u.lease_until <= clock_timestamp())
      and ai_buddy_private.explanation_blocker(j) is null
    order by u.available_at, j.created_at, u.ordinal, u.id limit 1 for update of u skip locked
  )
  update ai_buddy_private.explanation_units u set status = 'working', attempts = u.attempts + 1,
    lease_id = gen_random_uuid(), lease_until = clock_timestamp() + interval '45 seconds'
    from next_step where u.id = next_step.id returning u.id, u.lease_id;
end;
$$;

create function ai_buddy_private.explanation_step(step uuid, lease uuid)
returns table(input jsonb, options jsonb, locator jsonb)
language sql security definer set search_path = '' as $$
  update ai_buddy_private.explanation_units u set lease_until = clock_timestamp() + interval '45 seconds'
  from ai_buddy_private.explanation_jobs j
  where u.id = step and u.lease_id = lease and u.lease_until > clock_timestamp() and u.status = 'working'
    and j.id = u.job_id and j.status = 'active' and ai_buddy_private.explanation_blocker(j) is null
  returning u.input, j.options, u.locator;
$$;

create function ai_buddy_private.finish_explanation(step uuid, lease uuid, output jsonb, failure text,
  retry boolean, actual_model text, used_input integer, used_output integer)
returns void language plpgsql security definer set search_path = '' as $$
declare
  job ai_buddy_private.explanation_jobs;
  blocker text;
begin
  select j.* into job from ai_buddy_private.explanation_jobs j
    join ai_buddy_private.explanation_units u on u.job_id = j.id where u.id = step;
  if not found or job.status <> 'active' then
    return;
  end if;
  -- Order source mutation and publication on the same course lock.
  perform 1 from public.courses where id = job.course_id for update;
  blocker := ai_buddy_private.explanation_blocker(job);
  update ai_buddy_private.explanation_units u
  set status = case when blocker is not null then 'failed' when output is not null then 'ready'
        when retry and u.attempts < 3 then 'queued' else 'failed' end,
      result = case when blocker is null then output end,
      error_code = coalesce(blocker, failure), generated_model = actual_model,
      input_tokens = u.input_tokens + coalesce(used_input, 0), output_tokens = u.output_tokens + coalesce(used_output, 0),
      available_at = clock_timestamp() + make_interval(secs => 10 * u.attempts),
      lease_id = null, lease_until = null
  where u.id = step and u.lease_id = lease and u.lease_until > clock_timestamp() and u.status = 'working';
end;
$$;

revoke all on function ai_buddy_private.explanation_blocker(ai_buddy_private.explanation_jobs),
  ai_buddy_private.claim_explanation(text, text), ai_buddy_private.explanation_step(uuid, uuid),
  ai_buddy_private.finish_explanation(uuid, uuid, jsonb, text, boolean, text, integer, integer)
  from public, anon, authenticated;
grant execute on function ai_buddy_private.claim_explanation(text, text),
  ai_buddy_private.explanation_step(uuid, uuid),
  ai_buddy_private.finish_explanation(uuid, uuid, jsonb, text, boolean, text, integer, integer) to ai_buddy_worker;
