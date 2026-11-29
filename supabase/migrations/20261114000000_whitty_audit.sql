-- Whitty Hybrid - cloud audit trail
--
-- Apply in the Supabase SQL editor (or `supabase db push`). Both objects are
-- required: the table alone gives 403s because tables created with raw SQL do
-- not inherit Supabase's default grants for anon/authenticated/service_role.

create table if not exists public.whitty_audit (
  id bigint generated always as identity primary key,
  ts timestamptz not null default now(),
  client_ts timestamptz,
  tool text not null,
  args jsonb,
  result jsonb,
  approved boolean,
  source text
);

create index if not exists whitty_audit_ts_idx on public.whitty_audit (ts desc);
create index if not exists whitty_audit_tool_idx on public.whitty_audit (tool);

alter table public.whitty_audit enable row level security;

-- The server writes with the service_role key, which bypasses RLS.
-- No policies on purpose: the trail is not readable from a browser.

-- >>> THIS IS THE PART THAT MAKES IT WORK <<<
grant usage on schema public to service_role;
grant select, insert, update, delete on public.whitty_audit to service_role;
grant usage, select on all sequences in schema public to service_role;

comment on table public.whitty_audit is 'Whitty Hybrid cloud audit trail (server-written only)';
