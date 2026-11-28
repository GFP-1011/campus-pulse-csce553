-- M6 fix: people search. Run on shard_0 ONLY (the directory database), after directory.sql.
-- The directory becomes a global secondary index of users: one row per user with
-- the fields people search needs, so a name search is ONE indexed query instead of
-- a scatter to every shard. The user row on its own shard stays the source of truth;
-- display_name here is a copy written at registration and backfilled by
-- `python m6/shardctl.py migrate`.

do $$ begin
  if exists (select 1 from pg_namespace where nspname = 'extensions') then
    execute 'create extension if not exists pg_trgm with schema extensions';   -- Supabase
  else
    execute 'create extension if not exists pg_trgm';
  end if;
end $$;

alter table m6.user_directory add column if not exists display_name text;

do $$
declare ops text;
begin
  select quote_ident(n.nspname) || '.gin_trgm_ops' into ops
  from pg_opclass c join pg_namespace n on n.oid = c.opcnamespace
  where c.opcname = 'gin_trgm_ops' limit 1;
  if not exists (select 1 from pg_indexes where schemaname = 'm6' and indexname = 'user_directory_name_trgm') then
    execute format('create index user_directory_name_trgm on m6.user_directory using gin (lower(display_name) %s)', ops);
  end if;
  if not exists (select 1 from pg_indexes where schemaname = 'm6' and indexname = 'user_directory_email_trgm') then
    execute format('create index user_directory_email_trgm on m6.user_directory using gin (email %s)', ops);
  end if;
end $$;

-- Names/emails containing q (case-insensitive), prefix matches first, with a total
-- so a match past the first page is reachable.
create or replace function m6.search_people(q text, lim int default 20, off int default 0)
returns jsonb language sql stable as $$
  with qq as (  -- user text is matched literally: escape LIKE wildcards
    select replace(replace(replace(lower(q), '\', '\\'), '%', '\%'), '_', '\_') as p
  ),
  m as (
    select d.user_id, d.email, d.display_name,
           (lower(d.display_name) like qq.p || '%' or d.email like qq.p || '%') as prefix
    from m6.user_directory d, qq
    where d.display_name is not null
      and (lower(d.display_name) like '%' || qq.p || '%' or d.email like '%' || qq.p || '%')
  )
  select jsonb_build_object(
    'total', (select count(*) from m),
    'rows', coalesce((
      select jsonb_agg(jsonb_build_object('id', x.user_id, 'email', x.email, 'display_name', x.display_name)
                       order by x.prefix desc, lower(x.display_name), x.user_id)
      from (select * from m order by prefix desc, lower(display_name), user_id
            limit least(lim, 50) offset off) x), '[]'::jsonb));
$$;
