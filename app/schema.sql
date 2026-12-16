create table if not exists computers (
  id text primary key,                       -- stable ID; also part of the computer's token
  name text not null,
  kind text not null default 'collector' check (kind in ('collector', 'telemetry')),
  token_hash text not null,
  revoked boolean not null default false,
  created_at timestamptz not null default now(),
  last_seen timestamptz
);
create table if not exists sessions (
  session_id text primary key,
  computer_id text not null references computers,   -- the first computer that reported it
  title text,                                -- approved titles only; the collector filters them
  scheduled_task text,
  started_at timestamptz not null,
  claude_total numeric                       -- Claude Code's own running total, to compare with ours
);
create table if not exists requests (
  message_id text primary key,               -- one row per API reply, whoever reports it
  session_id text not null references sessions,
  computer_id text not null references computers,
  agent_id text,                             -- null = main conversation
  ts timestamptz not null,
  model text not null,
  speed text not null default 'standard',
  us_only boolean not null default false,
  skill text,                                -- name as reported; aliases are applied when reading
  label_source text not null,
  input_tokens bigint not null,
  cache_write_5m bigint not null,
  cache_write_1h bigint not null,
  cache_read bigint not null,
  output_tokens bigint not null,
  web_searches bigint not null default 0
);
create index if not exists requests_ts on requests (ts);
create index if not exists requests_session on requests (session_id);
create table if not exists telemetry_points (  -- from OpenTelemetry metrics (cloud sessions)
  point_key text primary key,                -- stops retried exports from counting twice
  computer_id text not null references computers,
  session_id text not null,
  ts timestamptz not null,
  model text not null,
  skill text,
  kind text not null,                        -- cost, input, output, cacheRead, cacheCreation
  value numeric not null
);
create table if not exists prices (            -- US dollars per million tokens
  model text not null,
  speed text not null default 'standard',
  valid_from date not null,
  input numeric not null, write_5m numeric not null, write_1h numeric not null,
  read numeric not null, output numeric not null,
  long_over bigint,                          -- prompts longer than this cost long_factor times as much
  long_factor numeric not null default 1,
  primary key (model, speed, valid_from)
);
create table if not exists skill_aliases (alias text primary key, skill text not null);
create table if not exists task_skills (task text primary key, skill text not null);
create table if not exists skill_colors (skill text primary key, slot int not null unique check (slot between 1 and 8));

-- List prices: https://platform.claude.com/docs/en/about-claude/pricing (read 2026-12-15).
-- For a price change, add a row with a later valid_from; older usage keeps its old price.
insert into prices (model, speed, valid_from, input, write_5m, write_1h, read, output, long_over, long_factor) values
  ('claude-fable-5-2',  'standard', '2025-01-01',  8, 10,    16, 0.20, 40, null, 1),
  ('claude-fable-5-2',  'fast',     '2025-01-01', 16, 20,    32, 0.40, 80, null, 1),
  ('claude-fable-5-1',  'standard', '2025-01-01', 10, 12.5,  20, 0.25, 50, null, 1),
  ('claude-fable-5',    'standard', '2025-01-01', 10, 12.5,  20, 1,    50, null, 1),
  ('claude-opus-5-5',   'standard', '2025-01-01',  4, 5,      8, 0.20, 20, null, 1),
  ('claude-opus-5-5',   'fast',     '2025-01-01',  8, 10,    16, 0.40, 40, null, 1),
  ('claude-opus-5',     'standard', '2025-01-01',  5, 6.25,  10, 0.50, 25, null, 1),
  ('claude-opus-5',     'fast',     '2025-01-01', 10, 12.5,  20, 1,    50, null, 1),
  ('claude-opus-4-8',   'standard', '2025-01-01',  5, 6.25,  10, 0.50, 25, null, 1),
  ('claude-opus-4-7',   'standard', '2025-01-01',  5, 6.25,  10, 0.50, 25, null, 1),
  ('claude-opus-4-6',   'standard', '2025-01-01',  5, 6.25,  10, 0.50, 25, null, 1),
  ('claude-opus-4-5',   'standard', '2025-01-01',  5, 6.25,  10, 0.50, 25, null, 1),
  ('claude-sonnet-5-5', 'standard', '2025-01-01',  2, 2.5,    4, 0.10, 10, null, 1),
  ('claude-sonnet-5',   'standard', '2025-01-01',  2, 2.5,    4, 0.20, 10, null, 1),
  ('claude-sonnet-4-6', 'standard', '2025-01-01',  3, 3.75,   6, 0.30, 15, null, 1),
  ('claude-sonnet-4-5', 'standard', '2025-01-01',  3, 3.75,   6, 0.30, 15, null, 1),
  ('claude-sonnet-4',   'standard', '2025-01-01',  3, 3.75,   6, 0.30, 15, null, 1),
  ('claude-haiku-5-5',  'standard', '2025-01-01', 0.10, 0.125, 0.20, 0.01, 0.50, 100000, 5),
  ('claude-haiku-4-5',  'standard', '2025-01-01',  1, 1.25,   2, 0.10,  5, null, 1)
on conflict do nothing;

-- One row per request or telemetry point, priced. Sessions with transcripts ignore telemetry,
-- so a session that reports both ways still counts once.
create or replace view usage_facts as
select r.ts, r.computer_id, r.session_id, r.skill, r.model, 1 as requests,
       r.input_tokens, r.cache_write_5m + r.cache_write_1h as cache_write, r.cache_read, r.output_tokens,
       (p.model is null) as unpriced,
       coalesce((r.input_tokens * p.input + r.cache_write_5m * p.write_5m + r.cache_write_1h * p.write_1h
                 + r.cache_read * p.read + r.output_tokens * p.output) / 1000000
         * case when r.input_tokens + r.cache_write_5m + r.cache_write_1h + r.cache_read > p.long_over
                then p.long_factor else 1 end
         * case when r.us_only then 1.1 else 1 end, 0) + r.web_searches * 0.01 as cost
from requests r
left join lateral (
  select * from prices p where p.model = r.model and p.speed = r.speed and p.valid_from <= r.ts::date
  order by p.valid_from desc limit 1
) p on true
union all
select t.ts, t.computer_id, t.session_id, t.skill, t.model, 0,
       case when t.kind = 'input' then t.value else 0 end, case when t.kind = 'cacheCreation' then t.value else 0 end,
       case when t.kind = 'cacheRead' then t.value else 0 end, case when t.kind = 'output' then t.value else 0 end,
       false, case when t.kind = 'cost' then t.value else 0 end
from telemetry_points t
where not exists (select 1 from requests r where r.session_id = t.session_id);
