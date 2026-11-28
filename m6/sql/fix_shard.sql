-- M6 fix (after-sharding repairs). Run on EVERY shard, after shard_schema.sql.
-- Additive and safe to re-run: no table is dropped, no existing column removed.
-- Applied by `python m6/shardctl.py migrate`, which also checks every shard ends
-- up at the same m6.schema_version.

create table if not exists m6.schema_version (
  id      int primary key default 1 check (id = 1),
  version int not null,
  applied_at timestamptz not null default now()
);

-- 1. Search document = post body (weight A) + author name (weight B), as in M5.
--    The author lives on the same shard as the post, so the name is copied at
--    publish time without a cross-shard call. PG17: SET EXPRESSION keeps the one
--    existing GIN index instead of adding a second one to every publish.
alter table m6.posts add column if not exists author_name text not null default '';
do $$ begin
  if not exists (select 1 from pg_attribute a join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
                 where a.attrelid = 'm6.posts'::regclass and a.attname = 'search'
                   and pg_get_expr(d.adbin, d.adrelid) like '%author_name%') then
    alter table m6.posts alter column search set expression as (
      setweight(to_tsvector('english', body), 'A') ||
      setweight(to_tsvector('english', author_name), 'B'));
  end if;
end $$;
update m6.posts p set author_name = u.display_name
from m6.users u where u.id = p.author_id and p.author_name = '';

-- Global "newest posts" scan on each shard, keyset order (created_at, id).
create index if not exists posts_created_id on m6.posts (created_at desc, id desc);

-- 2. Transactional outbox: the second write of a cross-shard operation is
--    recorded in the SAME local transaction as the first, then delivered by the
--    API (fast path) or by the outbox worker (after a crash or a shard outage).
create table if not exists m6.outbox (
  id              bigserial primary key,
  kind            text not null check (kind in ('fanout', 'follow', 'unfollow')),
  payload         jsonb not null,
  created_at      timestamptz not null default now(),
  attempts        int not null default 0,
  next_attempt_at timestamptz not null default now(),
  last_error      text,
  done_at         timestamptz
);
create index if not exists outbox_pending on m6.outbox (next_attempt_at) where done_at is null;

-- 2b. Comments live WITH THE POST (author's shard), like likes: a post's
--     conversation and its count are one-shard reads. The commenter may live on
--     another shard, so the commenter's name is copied in (no cross-shard FK).
create table if not exists m6.comments (
  id             uuid primary key,
  author_id      uuid not null,                 -- routing column (post's author)
  post_id        uuid not null,
  commenter_id   uuid not null,
  commenter_name text not null,
  body           text not null check (length(body) between 1 and 1000),
  created_at     timestamptz not null default now(),
  foreign key (author_id, post_id) references m6.posts (author_id, id) on delete cascade
);
create index if not exists comments_post_created on m6.comments (post_id, created_at, id);

-- 3. Publish: same local transaction as before, plus the author name and one
--    outbox row describing the remote copies (only when there are any).
drop function if exists m6.publish_post(uuid, uuid, text, text[]);
create function m6.publish_post(
    p_post uuid, p_author uuid, p_body text, p_tags text[],
    out post_created_at timestamptz, out remote_followers uuid[], out outbox_id bigint)
language plpgsql as $$
declare v_name text;
begin
  post_created_at := clock_timestamp();
  select display_name into v_name from m6.users where id = p_author;
  insert into m6.posts (id, author_id, author_name, body, created_at, updated_at)
  values (p_post, p_author, coalesce(v_name, ''), p_body, post_created_at, post_created_at);

  insert into m6.post_tags (author_id, post_id, tag)
  select p_author, p_post, t from unnest(p_tags) as t
  on conflict do nothing;

  insert into m6.feed_items (owner_id, created_at, post_id, author_id, preview)
  select x.owner, post_created_at, p_post, p_author, left(p_body, 80)
  from (select p_author as owner
        union
        select f.follower_id from m6.followers f where f.followee_id = p_author) x
  where exists (select 1 from m6.users u where u.id = x.owner);

  select coalesce(array_agg(f.follower_id), '{}') into remote_followers
  from m6.followers f
  where f.followee_id = p_author
    and not exists (select 1 from m6.users u where u.id = f.follower_id);

  if cardinality(remote_followers) > 0 then
    insert into m6.outbox (kind, payload)
    values ('fanout', jsonb_build_object('post_id', p_post, 'author_id', p_author,
            'preview', left(p_body, 80), 'created_at', post_created_at, 'owners', to_jsonb(remote_followers)))
    returning id into outbox_id;
  end if;
end $$;

-- 4. Post cards: the display fields for a list of post ids that live on this
--    shard. Likes live with the post, so count(*) and EXISTS are local.
drop function if exists m6.post_cards(uuid[], uuid);
create function m6.post_cards(p_ids uuid[], p_viewer uuid)
returns table (id uuid, author_id uuid, author_name text, body text, created_at timestamptz,
               updated_at timestamptz, tags text[], like_count bigint, liked_by_me boolean,
               comment_count bigint)
language sql stable as $$
  select p.id, p.author_id, p.author_name, p.body, p.created_at, p.updated_at,
         coalesce((select array_agg(t.tag order by t.tag) from m6.post_tags t where t.post_id = p.id), '{}'),
         (select count(*) from m6.likes l where l.post_id = p.id),
         exists (select 1 from m6.likes l where l.post_id = p.id and l.liker_id = p_viewer),
         (select count(*) from m6.comments m where m.post_id = p.id)
  from m6.posts p
  where p.id = any (p_ids);
$$;

-- 5. Per-shard half of the scatter-gather search. Returns this shard's top
--    `lim` rows (the caller asks for page*page_size), its local total, and its
--    hashtag facet counts (before the tag filter, like M5). One round trip.
--    ts_rank uses only the document and the query (no corpus statistics), so
--    ranks from different shards can be merged directly.
create or replace function m6.search_posts(
    q text, p_viewer uuid, p_author uuid default null, p_tag text default null,
    p_since timestamptz default null, p_sort text default 'relevance', lim int default 20,
    p_before_created timestamptz default null, p_before_id uuid default null,
    facet_lim int default 50)
returns jsonb language sql stable as $$
  with query as (select websearch_to_tsquery('english', q) as tsq),
  text_match as (
    select p.id, p.author_id, p.created_at, ts_rank(p.search, query.tsq) as rank
    from m6.posts p, query
    where p.search @@ query.tsq
      and (p_author is null or p.author_id = p_author)
      and (p_since  is null or p.created_at >= p_since)
  ),
  matches as (
    select m.* from text_match m
    where p_tag is null
       or exists (select 1 from m6.post_tags t where t.post_id = m.id and t.tag = lower(p_tag))
  ),
  page as (
    select m.* from matches m
    where p_sort <> 'newest' or p_before_created is null
       or (m.created_at, m.id) < (p_before_created, p_before_id)
    order by case when p_sort = 'newest' then null else m.rank end desc nulls last,
             m.created_at desc, m.id desc
    limit least(lim, 1000)
  ),
  facet_all as (
    select t.tag, count(*) as n
    from text_match m join m6.post_tags t on t.post_id = m.id
    group by t.tag
  ),
  facets as (select * from facet_all order by n desc, tag limit facet_lim)
  select jsonb_build_object(
    'total', (select count(*) from matches),
    'rows', coalesce((
        select jsonb_agg(jsonb_build_object(
                 'id', c.id, 'author_id', c.author_id, 'author_name', c.author_name, 'body', c.body,
                 'created_at', c.created_at, 'tags', c.tags, 'like_count', c.like_count,
                 'liked_by_me', c.liked_by_me, 'comment_count', c.comment_count, 'rank', pg.rank)
               order by case when p_sort = 'newest' then null else pg.rank end desc nulls last,
                        pg.created_at desc, pg.id desc)
        from page pg
        join lateral m6.post_cards(array[pg.id], p_viewer) c on true), '[]'::jsonb),
    'facets', coalesce((select jsonb_agg(jsonb_build_object('tag', tag, 'n', n) order by n desc, tag) from facets), '[]'::jsonb),
    'facets_complete', (select count(*) from facet_all) <= facet_lim);
$$;

-- 6. Per-shard half of the global "newest posts" feed: newest `lim` posts
--    strictly before the keyset cursor, plus this shard's total post count.
create or replace function m6.recent_posts(
    p_viewer uuid, lim int default 20,
    p_before_created timestamptz default null, p_before_id uuid default null)
returns jsonb language sql stable as $$
  with page as (
    select p.id, p.created_at from m6.posts p
    where p_before_created is null or (p.created_at, p.id) < (p_before_created, p_before_id)
    order by p.created_at desc, p.id desc
    limit least(lim, 100)
  )
  select jsonb_build_object(
    'total', (select count(*) from m6.posts),
    'rows', coalesce((
        select jsonb_agg(to_jsonb(c) order by c.created_at desc, c.id desc)
        from m6.post_cards(array(select id from page), p_viewer) c), '[]'::jsonb));
$$;

insert into m6.schema_version (id, version) values (1, 3)
on conflict (id) do update set version = excluded.version, applied_at = now();
