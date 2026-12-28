\set ON_ERROR_STOP on
begin;
create role anon;
create role authenticated;
create schema auth;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$
  select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;
create type public.chapter_status as enum ('pending', 'done');
create table public.books (id uuid primary key, user_id uuid not null, slug text, metadata jsonb);
create table public.chapters (
  id uuid primary key, user_id uuid not null, book_id uuid not null,
  chapter_index integer not null, text_content text, status public.chapter_status, metadata jsonb
);
\ir ../lovable-app/supabase/external/012_translation_leases.sql
insert into auth.users values ('00000000-0000-0000-0000-000000000001'), ('00000000-0000-0000-0000-000000000002');
insert into public.books values
  ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000001', 'demo', '{"bookmarks":{"a":1}}');
insert into public.chapters values
  ('00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000001',
   '00000000-0000-0000-0000-000000000003', 0, 'Synthetic source.', 'pending', '{"studio_id":1,"extra":{"firstPage":3}}');
set local role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-000000000001', true);
do $$
declare
  one uuid := '00000000-0000-0000-0000-000000000011';
  two uuid := '00000000-0000-0000-0000-000000000012';
  chapter jsonb := '{"book_id":"00000000-0000-0000-0000-000000000003","chapter_index":0,
                    "text_content":"Synthetic source.","status":"done","metadata":{"studio_id":1,
                    "text_ka":"Translated fixture","extra":{"firstPage":99,"translation_state":{"ka":{"status":"complete"}}}}}';
begin
  if not public.manage_translation_lease('demo', one, 'acquire') then raise exception 'Acquire failed'; end if;
  if public.manage_translation_lease('demo', two, 'acquire') then raise exception 'Concurrent lease allowed'; end if;
  if public.manage_translation_lease('demo', two, 'renew') then raise exception 'Stale lease renewed'; end if;
  if public.manage_translation_lease('demo', two, 'release') then raise exception 'Stale lease released'; end if;
  if not public.save_translation_delta('demo', one, chapter, '{"translatedLangs":["ka"]}', '{"language":"ka","text":""}') then
    raise exception 'Expected valid chapter acknowledgement';
  end if;
  begin
    perform public.save_translation_delta('demo', one, jsonb_set(chapter, '{text_content}', '"edited source"'));
    raise exception 'Changed source was overwritten';
  exception when raise_exception then
    if sqlerrm not like 'The cloud chapter changed.%' then raise; end if;
  end;
  begin
    perform public.save_translation_delta('demo', one,
      jsonb_set(chapter, '{metadata,text_ka}', '"Outdated fixture"'), null, '{"language":"ka","text":""}');
    raise exception 'Newer translation was overwritten';
  exception when raise_exception then
    if sqlerrm not like 'A newer translation is already saved.%' then raise; end if;
  end;
  perform public.manage_translation_lease('demo', one, 'release');
  if not public.manage_translation_lease('demo', two, 'acquire') then raise exception 'Takeover after release failed'; end if;
  begin
    perform public.save_translation_delta('demo', one, chapter);
    raise exception 'Old writer was accepted';
  exception when raise_exception then
    if sqlerrm <> 'Translation lease is no longer active' then raise; end if;
  end;
  perform set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-000000000002', true);
  if not public.manage_translation_lease('demo', one, 'acquire') then raise exception 'Other account is not isolated'; end if;
  begin
    perform public.save_translation_delta('demo', one, chapter);
    raise exception 'Other account overwrote the chapter';
  exception when raise_exception then
    if sqlerrm <> 'Cloud book is unavailable' then raise; end if;
  end;
end $$;
reset role;
do $$
begin
  if not exists(select 1 from public.books where metadata @> '{"bookmarks":{"a":1},"translatedLangs":["ka"]}') then
    raise exception 'Independent metadata was lost';
  end if;
  if not exists(select 1 from public.chapters where status = 'done'
      and metadata @> '{"text_ka":"Translated fixture","extra":{"firstPage":3}}') then
    raise exception 'Chapter state or original page data was lost';
  end if;
end $$;
rollback;
