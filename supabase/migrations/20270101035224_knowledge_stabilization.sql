alter table ai_buddy_private.knowledge_preferences
  add column consent_revision bigint not null default 0 check (consent_revision >= 0);

create function ai_buddy_private.advance_knowledge_consent() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.consent_revision := old.consent_revision + 1;
  return new;
end;
$$;
revoke all on function ai_buddy_private.advance_knowledge_consent() from public, anon, authenticated;
create trigger advance_knowledge_consent before update of allow_openai
on ai_buddy_private.knowledge_preferences for each row
when (old.allow_openai is distinct from new.allow_openai)
execute function ai_buddy_private.advance_knowledge_consent();

-- Apply the original source checks and optional publication locks before
-- reading the consent version. The only input is the caller's active lease.
create function ai_buddy_private.knowledge_job_snapshot(lock_source boolean)
returns table (object_key text, extension text, size_bytes integer, content_sha256 text,
               allow_openai boolean, consent_revision bigint)
language plpgsql volatile security definer set search_path = '' as $$
declare
  verified record;
begin
  select * into verified from ai_buddy_private.knowledge_job_source(lock_source);
  if not found then return; end if;

  -- Run this read after the locking statement has completed. It must see a
  -- consent update that committed while publication was waiting on the course.
  select p.allow_openai, p.consent_revision into allow_openai, consent_revision
  from ai_buddy_private.knowledge_preferences p
  where p.owner_id = split_part(verified.object_key, '/', 1)::uuid
    and p.course_id = split_part(verified.object_key, '/', 2)::uuid;
  object_key := verified.object_key;
  extension := verified.extension;
  size_bytes := verified.size_bytes;
  content_sha256 := verified.content_sha256;
  allow_openai := coalesce(allow_openai, false);
  consent_revision := coalesce(consent_revision, 0);
  return next;
end;
$$;
revoke all on function ai_buddy_private.knowledge_job_snapshot(boolean) from public, anon, authenticated;
grant execute on function ai_buddy_private.knowledge_job_snapshot(boolean) to ai_buddy_worker;

-- A transient embedding error may leave a lexical preview up while the same
-- generation retries. The final attempt keeps the useful partial revision.
create or replace function ai_buddy_private.finish_knowledge_attempt(result_phase text, result_error text, retryable boolean)
returns boolean language plpgsql security definer set search_path = '' as $$
begin
  if result_phase not in ('ready', 'partial', 'failed') then
    raise exception 'invalid worker result';
  end if;
  update ai_buddy_private.knowledge_jobs j set
    phase = case when retryable and result_phase <> 'ready' and j.attempts < 3 then 'queued' else result_phase end,
    error_code = result_error,
    available_at = clock_timestamp() + j.attempts * interval '10 seconds',
    finished_at = case when retryable and result_phase <> 'ready' and j.attempts < 3 then null else clock_timestamp() end,
    lease_token = null, lease_until = null, updated_at = clock_timestamp()
    where j.owner_id = nullif(current_setting('ai_buddy.owner_id', true), '')::uuid
      and j.material_id = nullif(current_setting('ai_buddy.material_id', true), '')::uuid
      and j.lease_token = nullif(current_setting('ai_buddy.lease_token', true), '')::uuid
      and j.generation = nullif(current_setting('ai_buddy.generation', true), '')::uuid
      and j.lease_until > clock_timestamp();
  return found;
end;
$$;

alter table ai_buddy_private.tutor_turns
  add column retrieval_ms integer check (retrieval_ms >= 0),
  add column generation_ms integer check (generation_ms >= 0),
  add column grounding_us integer check (grounding_us >= 0);
