-- Attachments are pointers to the existing private material lifecycle.
create table ai_buddy_private.learning_note_attachments (
  owner_id uuid not null,
  course_id uuid not null,
  note_id uuid not null,
  material_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (note_id, material_id),
  foreign key (owner_id, course_id, note_id)
    references ai_buddy_private.learning_notes (owner_id, course_id, id) on delete cascade,
  foreign key (owner_id, course_id, material_id)
    references public.materials (owner_id, course_id, id) on delete cascade
);
create index learning_note_attachment_material
  on ai_buddy_private.learning_note_attachments (owner_id, course_id, material_id);
alter table ai_buddy_private.learning_note_attachments enable row level security;
revoke all on ai_buddy_private.learning_note_attachments from public, anon, authenticated;
grant select, insert, delete on ai_buddy_private.learning_note_attachments to ai_buddy_api;
create policy api_owner on ai_buddy_private.learning_note_attachments for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);
