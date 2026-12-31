-- A login password is supplied out of band. This role is never assigned to the Data API.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'ai_buddy_api') then
    create role ai_buddy_api login noinherit;
  end if;
end $$;
grant usage on schema public to ai_buddy_api;

create table public.courses (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null default auth.uid() references auth.users(id) on delete restrict,
  title text not null check (char_length(btrim(title)) between 1 and 100),
  description text not null default '' check (char_length(description) <= 1000),
  status text not null default 'active' check (status in ('active', 'deleting')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (owner_id, id)
);
create index courses_owner_updated_idx on public.courses (owner_id, updated_at desc, id);

create table public.materials (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  request_id uuid not null,
  display_name text not null check (char_length(display_name) between 1 and 180),
  extension text not null check (extension in ('pdf', 'pptx', 'docx', 'txt', 'md', 'png', 'jpg', 'jpeg', 'webp')),
  media_type text not null,
  size_bytes integer not null check (size_bytes between 1 and 52428800),
  -- Used to reject reuse of a retry ID with different bytes.
  content_sha256 text not null check (content_sha256 ~ '^[a-f0-9]{64}$'),
  object_key text generated always as (owner_id::text || '/' || course_id::text || '/' || id::text) stored unique,
  status text not null default 'uploading' check (status in ('uploading', 'uploaded', 'failed', 'deleting')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete restrict,
  unique (owner_id, course_id, request_id)
);
create index materials_course_created_idx on public.materials (owner_id, course_id, created_at desc, id);

create schema ai_buddy_private;
revoke all on schema ai_buddy_private from public, anon, authenticated;
grant usage on schema ai_buddy_private to ai_buddy_api;

-- Also retains the address of any late write after an interrupted Storage request.
create table ai_buddy_private.storage_cleanup (
  object_key text primary key,
  recheck_after timestamptz not null default now() + interval '24 hours'
);
create index storage_cleanup_due_idx on ai_buddy_private.storage_cleanup (recheck_after);
grant select, insert, delete on ai_buddy_private.storage_cleanup to ai_buddy_api;
grant update (recheck_after) on ai_buddy_private.storage_cleanup to ai_buddy_api;

create function ai_buddy_private.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at = now();
  return new;
end;
$$;
revoke all on function ai_buddy_private.touch_updated_at() from public;
create trigger course_updated before update on public.courses
for each row execute function ai_buddy_private.touch_updated_at();
create trigger material_updated before update on public.materials
for each row execute function ai_buddy_private.touch_updated_at();

alter table public.courses enable row level security;
alter table public.materials enable row level security;
revoke all on public.courses, public.materials from public, anon, authenticated, ai_buddy_api;

grant select on public.courses to authenticated;
grant insert (title, description), update (title, description) on public.courses to authenticated;
grant select, delete on public.courses, public.materials to ai_buddy_api;
grant insert (owner_id, title, description), update (title, description, status, updated_at) on public.courses to ai_buddy_api;
grant insert (owner_id, course_id, request_id, display_name, extension, media_type, size_bytes, content_sha256),
  update (display_name, status) on public.materials to ai_buddy_api;
grant select (id, course_id, display_name, extension, media_type, size_bytes, status,
  created_at, updated_at, object_key) on public.materials to authenticated;

create policy courses_owner_read on public.courses for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy courses_owner_create on public.courses for insert to authenticated
  with check ((select auth.uid()) = owner_id and status = 'active');
create policy courses_owner_edit on public.courses for update to authenticated
  using ((select auth.uid()) = owner_id and status = 'active')
  with check ((select auth.uid()) = owner_id and status = 'active');
create policy courses_api_owner on public.courses for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);
create policy materials_owner_read on public.materials for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy materials_api_owner on public.materials for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('course-materials', 'course-materials', false, 52428800, array[
  'application/pdf', 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'text/plain',
  'text/markdown', 'image/png', 'image/jpeg', 'image/webp'
]);

-- Authenticated users can only read existing, verified files from active courses.
-- No user Storage insert/update/delete policies: the API validates every upload.
create policy academic_materials_owner_read on storage.objects as permissive for select to authenticated
  using (bucket_id = 'course-materials' and exists (
    select 1 from public.materials m join public.courses c on c.id = m.course_id
    where m.object_key = name and m.status = 'uploaded' and c.status = 'active'
      and (select auth.uid()) = c.owner_id
  ));
