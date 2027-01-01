alter table public.materials
  add column deletion_attempts integer not null default 0,
  add column deletion_retry_at timestamptz not null default now();
alter table ai_buddy_private.storage_cleanup
  add column attempts integer not null default 0;
create index materials_deletion_due_idx
  on public.materials (deletion_retry_at, course_id, id) where status = 'deleting';
create index courses_deleting_idx on public.courses (id) where status = 'deleting';

-- Claim the same course lock used by the API before making an external call.
-- An empty, deleting course can be reclaimed even if the API originally crashed
-- before removing its first file.
create function ai_buddy_private.claim_storage_deletion()
returns table (material_id uuid, object_key text)
language plpgsql security definer set search_path = '' as $$
declare
  selected_course uuid;
begin
  select c.id into selected_course
    from public.courses c
    where exists (select 1 from public.materials m where m.course_id = c.id
                   and m.status = 'deleting' and m.deletion_retry_at <= now())
       or (c.status = 'deleting' and not exists
          (select 1 from public.materials m where m.course_id = c.id))
    order by c.id limit 1 for update of c skip locked;
  if not found then
    return;
  end if;
  delete from public.courses c where c.id = selected_course and c.status = 'deleting'
    and not exists (select 1 from public.materials m where m.course_id = c.id);
  if found then
    return query select null::uuid, null::text;
    return;
  end if;
  return query
    select m.id, m.object_key from public.materials m where m.course_id = selected_course
      and m.status = 'deleting' and m.deletion_retry_at <= now()
    order by m.deletion_retry_at, m.id limit 1 for update;
end;
$$;

create function ai_buddy_private.finish_storage_deletion(material uuid, removed boolean)
returns void language plpgsql security definer set search_path = '' as $$
declare
  item public.materials%rowtype;
begin
  select m.* into item from public.materials m where m.id = material and m.status = 'deleting' for update;
  if not found then
    return;
  end if;
  if removed then
    insert into ai_buddy_private.storage_cleanup (object_key) values (item.object_key)
      on conflict (object_key) do update set recheck_after = excluded.recheck_after;
    delete from public.materials where id = material;
    update public.courses set updated_at = now() where id = item.course_id and status = 'active';
  else
    update public.materials
       set deletion_attempts = least(8, item.deletion_attempts + 1),
           deletion_retry_at = now() + make_interval(secs => least(3600, 15 * (1 << least(8, item.deletion_attempts))))
     where id = material;
  end if;
end;
$$;

-- These addresses are produced by the upload/deletion path. Validate legacy
-- records and exclude any key still represented by an original.
create function ai_buddy_private.claim_storage_recheck()
returns text language sql security definer set search_path = '' as $$
  select c.object_key from ai_buddy_private.storage_cleanup c
    where c.recheck_after <= now()
      and c.object_key ~ '^([a-f0-9-]{36}/){2}[a-f0-9-]{36}$'
      and not exists (select 1 from public.materials m where m.object_key = c.object_key)
    order by c.recheck_after, c.object_key limit 1 for update skip locked;
$$;

create function ai_buddy_private.finish_storage_recheck(key text, removed boolean)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if removed then
    delete from ai_buddy_private.storage_cleanup where object_key = key and recheck_after <= now();
  else
    update ai_buddy_private.storage_cleanup
       set attempts = least(8, attempts + 1),
           recheck_after = now() + make_interval(secs => least(3600, 15 * (1 << least(8, attempts))))
     where object_key = key and recheck_after <= now();
  end if;
end;
$$;

revoke all on function ai_buddy_private.claim_storage_deletion(),
  ai_buddy_private.finish_storage_deletion(uuid, boolean), ai_buddy_private.claim_storage_recheck(),
  ai_buddy_private.finish_storage_recheck(text, boolean) from public, anon, authenticated;
grant execute on function ai_buddy_private.claim_storage_deletion(),
  ai_buddy_private.finish_storage_deletion(uuid, boolean), ai_buddy_private.claim_storage_recheck(),
  ai_buddy_private.finish_storage_recheck(text, boolean) to ai_buddy_worker;
