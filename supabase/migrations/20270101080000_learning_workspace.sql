-- Learning records are written exclusively by the verified FastAPI role.
set search_path = ai_buddy_private, public, pg_catalog;

create table learning_notes (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  title text not null check (length(title) between 1 and 120),
  document jsonb not null check (jsonb_typeof(document) = 'object'),
  citations jsonb not null default '[]',
  revision integer not null default 1 check (revision > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade
);

create table learning_note_revisions (
  owner_id uuid not null,
  course_id uuid not null,
  note_id uuid not null,
  revision integer not null,
  mutation_id uuid not null,
  title text not null,
  document jsonb not null,
  citations jsonb not null,
  created_at timestamptz not null default now(),
  primary key (note_id, revision),
  unique (note_id, mutation_id),
  foreign key (owner_id, course_id, note_id) references learning_notes (owner_id, course_id, id) on delete cascade
);

create table learning_topics (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  parent_id uuid,
  name text not null check (length(name) between 1 and 100),
  name_key text not null,
  description text not null default '',
  citations jsonb not null default '[]',
  archived boolean not null default false,
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade,
  foreign key (owner_id, course_id, parent_id) references learning_topics (owner_id, course_id, id) deferrable initially deferred,
  check (parent_id is distinct from id)
);
create unique index learning_topic_names on learning_topics (owner_id, course_id, name_key) where not archived;

create table learning_objectives (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  topic_id uuid not null,
  description text not null check (length(description) between 1 and 240),
  archived boolean not null default false,
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id, topic_id) references learning_topics (owner_id, course_id, id) on delete cascade
);

create table learning_jobs (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  request_id uuid not null,
  kind text not null check (kind in ('notes','quiz','cards','topics','grade')),
  input jsonb not null,
  result jsonb,
  status text not null default 'pending' check (status in ('pending','complete','failed','canceled')),
  consent_revision bigint,
  error_code text,
  model text,
  input_tokens integer not null default 0 check (input_tokens >= 0),
  output_tokens integer not null default 0 check (output_tokens >= 0),
  elapsed_ms integer,
  created_at timestamptz not null default now(),
  deadline timestamptz not null default (now() + interval '120 seconds'),
  finished_at timestamptz,
  unique (owner_id, course_id, request_id),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade
);
create unique index learning_job_pending on learning_jobs (owner_id) where status = 'pending';
create index learning_job_rate on learning_jobs (owner_id, created_at desc);

create table learning_quizzes (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  title text not null,
  language text not null,
  created_at timestamptz not null default now(),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade
);

create table learning_questions (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  quiz_id uuid not null,
  topic_id uuid not null,
  objective_id uuid,
  ordinal integer not null check (ordinal between 0 and 19),
  kind text not null check (kind in ('choice','boolean','short','blank')),
  prompt text not null,
  options jsonb not null,
  accepted jsonb not null,
  rubric jsonb not null,
  explanation text not null,
  difficulty text not null check (difficulty in ('beginner','intermediate','advanced')),
  citations jsonb not null,
  unique (quiz_id, ordinal),
  unique (owner_id, course_id, quiz_id, id),
  foreign key (owner_id, course_id, quiz_id) references learning_quizzes (owner_id, course_id, id) on delete cascade,
  foreign key (owner_id, course_id, topic_id) references learning_topics (owner_id, course_id, id) deferrable initially deferred,
  foreign key (owner_id, course_id, objective_id) references learning_objectives (owner_id, course_id, id) deferrable initially deferred
);

create table learning_attempts (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  quiz_id uuid not null,
  request_id uuid not null,
  grading_job_id uuid,
  status text not null default 'in_progress' check (status in ('in_progress','grading','submitted')),
  revision integer not null default 1,
  score numeric(5,2) check (score between 0 and 100),
  created_at timestamptz not null default now(),
  submitted_at timestamptz,
  unique (owner_id, course_id, quiz_id, id),
  unique (owner_id, course_id, id),
  unique (owner_id, course_id, quiz_id, request_id),
  foreign key (owner_id, course_id, quiz_id) references learning_quizzes (owner_id, course_id, id) on delete cascade,
  foreign key (owner_id, course_id, grading_job_id) references learning_jobs (owner_id, course_id, id) deferrable initially deferred
);
create unique index learning_one_open_attempt on learning_attempts (owner_id, course_id, quiz_id)
  where status in ('in_progress','grading');

create table learning_answers (
  owner_id uuid not null,
  course_id uuid not null,
  quiz_id uuid not null,
  attempt_id uuid not null,
  question_id uuid not null,
  answer text not null check (length(answer) <= 1500),
  flagged boolean not null default false,
  grade jsonb,
  primary key (attempt_id, question_id),
  unique (owner_id, course_id, attempt_id, question_id),
  foreign key (owner_id, course_id, quiz_id, attempt_id)
    references learning_attempts (owner_id, course_id, quiz_id, id) on delete cascade,
  foreign key (owner_id, course_id, quiz_id, question_id)
    references learning_questions (owner_id, course_id, quiz_id, id) on delete cascade
);

create table learning_decks (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  topic_id uuid,
  title text not null check (length(title) between 1 and 120),
  created_at timestamptz not null default now(),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id) references public.courses (owner_id, id) on delete cascade,
  foreign key (owner_id, course_id, topic_id) references learning_topics (owner_id, course_id, id) deferrable initially deferred
);

create table learning_cards (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  deck_id uuid not null,
  front text not null check (length(front) between 1 and 1200),
  back text not null check (length(back) between 1 and 2400),
  citations jsonb not null default '[]',
  archived boolean not null default false,
  due_at timestamptz not null default now(),
  unique (owner_id, course_id, deck_id, id),
  foreign key (owner_id, course_id, deck_id) references learning_decks (owner_id, course_id, id) on delete cascade
);

create table learning_review_sessions (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  deck_id uuid not null,
  created_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (owner_id, course_id, deck_id, id),
  foreign key (owner_id, course_id, deck_id) references learning_decks (owner_id, course_id, id) on delete cascade
);
create unique index learning_open_review on learning_review_sessions (owner_id, course_id, deck_id) where finished_at is null;

create table learning_reviews (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  deck_id uuid not null,
  session_id uuid not null,
  card_id uuid not null,
  rating text not null check (rating in ('again','hard','good','easy')),
  reviewed_at timestamptz not null default now(),
  due_at timestamptz not null,
  unique (session_id, card_id),
  unique (owner_id, course_id, id),
  foreign key (owner_id, course_id, deck_id, card_id)
    references learning_cards (owner_id, course_id, deck_id, id) on delete cascade,
  foreign key (owner_id, course_id, deck_id, session_id)
    references learning_review_sessions (owner_id, course_id, deck_id, id) on delete cascade
);

create table learning_evidence (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  course_id uuid not null,
  topic_id uuid not null,
  attempt_id uuid,
  question_id uuid,
  review_id uuid,
  difficulty text check (difficulty in ('beginner','intermediate','advanced')),
  outcome numeric(5,4) not null check (outcome between 0 and 1),
  assessed_at timestamptz not null default now(),
  unique (attempt_id, question_id),
  unique (review_id),
  check ((attempt_id is not null and question_id is not null and difficulty is not null and review_id is null)
      or (attempt_id is null and question_id is null and difficulty is null and review_id is not null)),
  foreign key (owner_id, course_id, topic_id) references learning_topics (owner_id, course_id, id) deferrable initially deferred,
  foreign key (owner_id, course_id, attempt_id, question_id)
    references learning_answers (owner_id, course_id, attempt_id, question_id) on delete cascade,
  foreign key (owner_id, course_id, review_id)
    references learning_reviews (owner_id, course_id, id) on delete cascade
);
create index learning_evidence_topic on learning_evidence (owner_id, course_id, topic_id, assessed_at desc);

do $$
declare relation text;
begin
  foreach relation in array array[
    'learning_notes','learning_note_revisions','learning_topics','learning_objectives','learning_jobs',
    'learning_quizzes','learning_questions','learning_attempts','learning_answers','learning_decks',
    'learning_cards','learning_review_sessions','learning_reviews','learning_evidence'
  ] loop
    execute format('alter table ai_buddy_private.%I enable row level security', relation);
    execute format('revoke all on ai_buddy_private.%I from public, anon, authenticated', relation);
    execute format('grant select, insert on ai_buddy_private.%I to ai_buddy_api', relation);
    execute format($policy$create policy api_owner on ai_buddy_private.%I for all to ai_buddy_api
      using ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)
      with check ((select nullif(current_setting('ai_buddy.owner_id', true), '')::uuid) = owner_id)$policy$, relation);
    execute format('create index on ai_buddy_private.%I (owner_id, course_id)', relation);
  end loop;
end
$$;

grant update on learning_notes, learning_topics, learning_objectives, learning_jobs, learning_questions,
  learning_attempts, learning_answers, learning_decks, learning_cards, learning_review_sessions,
  learning_evidence to ai_buddy_api;
grant delete on learning_notes to ai_buddy_api;
reset search_path;
