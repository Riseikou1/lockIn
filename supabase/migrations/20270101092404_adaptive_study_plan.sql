create table ai_buddy_private.study_plans (
  owner_id uuid primary key references auth.users(id) on delete cascade,
  revision integer not null check (revision > 0),
  input jsonb not null check (jsonb_typeof(input) = 'object'),
  tasks jsonb not null check (jsonb_typeof(tasks) = 'array' and jsonb_array_length(tasks) <= 100),
  updated_at timestamptz not null default now()
);
alter table ai_buddy_private.study_plans enable row level security;
revoke all on ai_buddy_private.study_plans from public, anon, authenticated;
grant select, insert, update on ai_buddy_private.study_plans to ai_buddy_api;
create policy study_plans_owner on ai_buddy_private.study_plans for all to ai_buddy_api
  using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
  with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id);
