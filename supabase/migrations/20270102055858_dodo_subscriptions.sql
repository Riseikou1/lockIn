-- Server-owned payment state. Never expose these tables through the Data API.
create table ai_buddy_private.billing_checkouts (
  id uuid primary key,
  owner_id uuid not null references auth.users(id) on delete cascade,
  environment text not null check (environment in ('test_mode','live_mode')),
  product_id text not null,
  session_id text,
  checkout_url text,
  created_at timestamptz not null default now(),
  unique(owner_id,id)
);
create index billing_checkout_owner on ai_buddy_private.billing_checkouts (owner_id, created_at desc);

create table ai_buddy_private.billing_subscriptions (
  environment text not null,
  subscription_id text not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  checkout_id uuid not null,
  product_id text not null,
  customer_id text not null,
  status text not null,
  paid_until timestamptz,
  cancel_at_period_end boolean not null default false,
  verified_at timestamptz not null default now(),
  primary key (environment, subscription_id),
  foreign key (owner_id,checkout_id) references ai_buddy_private.billing_checkouts(owner_id,id) on delete cascade
);
create index billing_subscription_owner on ai_buddy_private.billing_subscriptions (owner_id, environment, paid_until desc);

create table ai_buddy_private.billing_events (
  environment text not null,
  event_id text not null,
  subscription_id text not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  event_type text not null,
  received_at timestamptz not null default now(),
  primary key (environment, event_id, subscription_id)
);
create table ai_buddy_private.billing_preferences (
  owner_id uuid primary key references auth.users(id) on delete cascade,
  access_mode text not null check (access_mode in ('auto','pro','byok'))
);
create table ai_buddy_private.billing_ai_usage (
  owner_id uuid not null references auth.users(id) on delete cascade,
  day date not null,
  requests integer not null default 0 check (requests >= 0),
  output_tokens integer not null default 0 check (output_tokens >= 0),
  primary key (owner_id, day)
);
create table ai_buddy_private.billing_ai_requests (
  id uuid primary key,
  owner_id uuid not null references auth.users(id) on delete cascade,
  day date not null,
  reserved_tokens integer not null check (reserved_tokens >= 0),
  finished boolean not null default false,
  created_at timestamptz not null default now()
);
create index billing_ai_request_owner on ai_buddy_private.billing_ai_requests (owner_id, created_at desc);

do $$
declare tab text;
begin
  foreach tab in array array['billing_checkouts','billing_subscriptions','billing_events',
                            'billing_preferences','billing_ai_usage','billing_ai_requests'] loop
    execute format('alter table ai_buddy_private.%I enable row level security', tab);
    execute format('revoke all on ai_buddy_private.%I from public, anon, authenticated', tab);
    execute format('grant select, insert, update, delete on ai_buddy_private.%I to ai_buddy_api', tab);
    execute format('create policy api_owner on ai_buddy_private.%I for all to ai_buddy_api
      using (owner_id = (select nullif(current_setting(''ai_buddy.owner_id'', true), '''')::uuid))
      with check (owner_id = (select nullif(current_setting(''ai_buddy.owner_id'', true), '''')::uuid))', tab);
  end loop;
end $$;
