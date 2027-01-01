-- Existing course IDs stay as the learning and Storage scope. The library
-- tracks placement independently so moving a file preserves its citations,
-- object key, processing revisions and assessment history.
alter table public.courses
  add column parent_id uuid,
  add column trashed_at timestamptz,
  add constraint course_parent_same_owner foreign key (owner_id, parent_id)
    references public.courses (owner_id, id) on delete restrict;

alter table public.materials
  add column library_folder_id uuid,
  add constraint material_folder_same_owner foreign key (owner_id, library_folder_id)
    references public.courses (owner_id, id) on delete restrict;

create index courses_parent_idx on public.courses (owner_id, parent_id);
create index materials_folder_idx on public.materials (owner_id, library_folder_id)
  where library_folder_id is not null;
grant insert (parent_id), update (parent_id, trashed_at) on public.courses to ai_buddy_api;
grant update (library_folder_id) on public.materials to ai_buddy_api;

create function ai_buddy_private.lock_library_tree(owner uuid) returns void
language sql set search_path = '' as $$
  select pg_advisory_xact_lock(hashtextextended(owner::text, 41628));
$$;

create function ai_buddy_private.check_folder_parent() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.parent_id is null then
    return new;
  end if;
  perform ai_buddy_private.lock_library_tree(new.owner_id);
  if new.parent_id = new.id or exists (
    with recursive ancestors as (
      select c.id, c.parent_id from public.courses c
        where c.id = new.parent_id and c.owner_id = new.owner_id
      union
      select c.id, c.parent_id from public.courses c
        join ancestors a on a.parent_id = c.id where c.owner_id = new.owner_id
    )
    select 1 from ancestors where id = new.id
  ) then
    raise check_violation using constraint = 'folder_parent_cycle';
  end if;
  return new;
end;
$$;
create trigger check_folder_parent before insert or update of parent_id on public.courses
for each row execute function ai_buddy_private.check_folder_parent();

create function ai_buddy_private.visible_library_folders() returns setof uuid
language sql stable set search_path = '' as $$
  with recursive tree as (
    select c.id from public.courses c
      where c.parent_id is null and c.status = 'active' and c.trashed_at is null
    union all
    select c.id from public.courses c join tree on tree.id = c.parent_id
      where c.status = 'active' and c.trashed_at is null
  )
  select id from tree;
$$;

revoke all on function ai_buddy_private.lock_library_tree(uuid),
  ai_buddy_private.check_folder_parent(), ai_buddy_private.visible_library_folders() from public, anon, authenticated;
grant execute on function ai_buddy_private.lock_library_tree(uuid),
  ai_buddy_private.check_folder_parent(), ai_buddy_private.visible_library_folders() to ai_buddy_api;
