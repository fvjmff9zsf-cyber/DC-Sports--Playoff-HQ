-- Paste all of this into Supabase > SQL Editor > New query, then press Run. Run it once.
create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade default auth.uid(),
  name text not null check (char_length(name) between 2 and 16 and name ~ '^[A-Za-z0-9 _.-]+$')
);
create unique index profiles_name on public.profiles (lower(name));
create table public.picks (
  user_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  game_id text not null check (game_id ~ '^[0-9]{2}-[A-Z]{2,3}-[A-Z]{2,3}$'),
  away int not null check (away between 0 and 99),
  home int not null check (home between 0 and 99),
  updated_at timestamptz not null default now(),
  primary key (user_id, game_id)
);
create table public.saves (
  user_id uuid primary key default auth.uid() references auth.users(id) on delete cascade,
  data jsonb not null check (pg_column_size(data) < 200000),
  updated_at timestamptz not null default now()
);
-- The server, not the phone, decides when a pick was made.
create function public.stamp_pick() returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and new.away = old.away and new.home = old.home then new.updated_at := old.updated_at;
  else new.updated_at := now(); end if;
  return new;
end $$;
create trigger stamp_pick before insert or update on public.picks for each row execute function public.stamp_pick();

alter table public.profiles enable row level security;
alter table public.picks enable row level security;
alter table public.saves enable row level security;
create policy "read names" on public.profiles for select using (true);
create policy "add own name" on public.profiles for insert to authenticated with check (id = auth.uid());
create policy "change own name" on public.profiles for update to authenticated using (id = auth.uid()) with check (id = auth.uid());
create policy "delete own name" on public.profiles for delete to authenticated using (id = auth.uid());
create policy "read picks" on public.picks for select using (true);
create policy "add own pick" on public.picks for insert to authenticated with check (user_id = auth.uid());
create policy "change own pick" on public.picks for update to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "delete own pick" on public.picks for delete to authenticated using (user_id = auth.uid());
create policy "own save" on public.saves for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());

revoke all on public.profiles, public.picks, public.saves from anon, authenticated;
grant select on public.profiles, public.picks to anon, authenticated;
grant insert, update, delete on public.profiles, public.picks to authenticated;
grant select, insert, update, delete on public.saves to authenticated;
