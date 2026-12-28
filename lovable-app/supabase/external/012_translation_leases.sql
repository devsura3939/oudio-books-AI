-- Account-scoped translation lease with server-side expiry.
create table if not exists public.translation_leases (
  user_id uuid not null references auth.users(id) on delete cascade,
  book_key text not null,
  token uuid not null,
  expires_at timestamptz not null,
  primary key (user_id, book_key)
);
alter table public.translation_leases enable row level security;
revoke all on public.translation_leases from public, anon, authenticated;

create or replace function public.manage_translation_lease(p_book_key text, p_token uuid, p_action text)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  owner_id uuid := auth.uid();
begin
  if owner_id is null or p_book_key is null or length(p_book_key) not between 1 and 256 or p_token is null then
    raise exception 'Invalid translation lease request';
  end if;

  if p_action = 'acquire' then
    insert into public.translation_leases as lease (user_id, book_key, token, expires_at)
    values (owner_id, p_book_key, p_token, clock_timestamp() + interval '60 seconds')
    on conflict (user_id, book_key) do update
      set token = excluded.token, expires_at = clock_timestamp() + interval '60 seconds'
      where lease.expires_at <= clock_timestamp() or lease.token = excluded.token;
  elsif p_action = 'renew' then
    update public.translation_leases
      set expires_at = clock_timestamp() + interval '60 seconds'
      where user_id = owner_id and book_key = p_book_key and token = p_token and expires_at > clock_timestamp();
  elsif p_action = 'release' then
    delete from public.translation_leases where user_id = owner_id and book_key = p_book_key and token = p_token;
  else
    raise exception 'Invalid translation lease operation';
  end if;
  return found;
end;
$$;

revoke all on function public.manage_translation_lease(text, uuid, text) from public, anon;
grant execute on function public.manage_translation_lease(text, uuid, text) to authenticated;
notify pgrst, 'reload schema';


-- Verify ownership and the active worker in the same transaction as the chapter write.
create or replace function public.save_translation_delta(
  p_book_key text,
  p_token uuid,
  p_chapter jsonb,
  p_book_patch jsonb default null,
  p_expected jsonb default null
)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  owner_id uuid := auth.uid();
  book_row uuid := (p_chapter->>'book_id')::uuid;
  chapter_number integer := (p_chapter->>'chapter_index')::integer;
  new_meta jsonb := p_chapter->'metadata';
  old_chapter public.chapters%rowtype;
  current_translation text;
  incoming_translation text;
begin
  perform 1 from public.translation_leases
    where user_id = owner_id and book_key = p_book_key and token = p_token
      and expires_at > clock_timestamp()
    for update;
  if not found then raise exception 'Translation lease is no longer active'; end if;

  -- Match the same key that was leased. A caller cannot lease one book and write another.
  perform 1 from public.books
    where id = book_row and user_id = owner_id and (slug = p_book_key or id::text = p_book_key)
    for update;
  if not found then raise exception 'Cloud book is unavailable'; end if;

  select * into old_chapter from public.chapters
    where book_id = book_row and chapter_index = chapter_number
    for update;
  if not found then raise exception 'Cloud chapter is unavailable'; end if;
  if old_chapter.user_id <> owner_id
      or old_chapter.text_content is distinct from p_chapter->>'text_content'
      or (old_chapter.metadata->>'studio_id' is not null and
          old_chapter.metadata->>'studio_id' is distinct from new_meta->>'studio_id') then
    raise exception 'The cloud chapter changed. Review before syncing the translation.';
  end if;

  -- An already-applied mutation may be replayed. A different translation saved
  -- since the mutation was created requires review, even if the source is unchanged.
  if p_expected->>'language' = 'ka' then
    current_translation := old_chapter.metadata->>'text_ka';
    incoming_translation := new_meta->>'text_ka';
  elsif p_expected->>'language' = 'en' then
    current_translation := old_chapter.metadata->'extra'->>'text_en';
    incoming_translation := new_meta->'extra'->>'text_en';
  end if;
  if p_expected is not null
      and coalesce(current_translation, '') <> coalesce(p_expected->>'text', '')
      and coalesce(current_translation, '') <> coalesce(incoming_translation, '') then
    raise exception 'A newer translation is already saved. Review before syncing.';
  end if;

  update public.chapters
    set status = (p_chapter->>'status')::public.chapter_status,
        metadata = coalesce(old_chapter.metadata, '{}'::jsonb)
          || jsonb_build_object(
            'text_ka', new_meta->'text_ka',
            'extra', coalesce(old_chapter.metadata->'extra', '{}'::jsonb)
              || (select coalesce(jsonb_object_agg(key, value), '{}'::jsonb)
                  from jsonb_each(coalesce(new_meta->'extra', '{}'::jsonb))
                  where key in ('text_en', 'title_ka', 'title_en', 'translation_state',
                                'translation_history', 'metadata')))
    where id = old_chapter.id;

  if p_book_patch is not null then
    update public.books
      set metadata = coalesce(metadata, '{}'::jsonb)
        || (select coalesce(jsonb_object_agg(key, value), '{}'::jsonb)
            from jsonb_each(p_book_patch)
            where key in ('translatedLangs', 'glossary', 'translation_telemetry'))
      where id = book_row;
  end if;
  return true;
end;
$$;
revoke all on function public.save_translation_delta(text, uuid, jsonb, jsonb, jsonb) from public, anon;
grant execute on function public.save_translation_delta(text, uuid, jsonb, jsonb, jsonb) to authenticated;
notify pgrst, 'reload schema';
