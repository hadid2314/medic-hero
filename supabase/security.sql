-- Medic Hero: extra locks. Safe to run more than once. Run it in Supabase > SQL Editor.

-- 1. Only the site owner can list the uploaded files. Photos on the site still load,
--    because the bucket is public and public links don't need this rule.
drop policy if exists "media read" on storage.objects;
create policy "media read" on storage.objects for select to authenticated
  using (bucket_id = 'media' and public.is_admin());

-- 2. Nobody but the database itself can read the list of owner emails.
revoke all on public.admins from anon, authenticated;

-- 3. One email address can only be on the list once, whatever the capitals.
create unique index if not exists subscribers_email_lower on public.subscribers (lower(email));
