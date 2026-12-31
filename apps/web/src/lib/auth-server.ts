import 'server-only';
import { createServerClient } from '@supabase/ssr';
import { cookies } from 'next/headers';
import { authKey, authUrl } from '@/lib/env';

export async function serverAuth() {
  if (!authUrl || !authKey) return null;
  const jar = await cookies();
  return createServerClient(authUrl, authKey, {
    cookies: {
      getAll: () => jar.getAll(),
      setAll: (values) => {
        try {
          values.forEach(({ name, value, options }) => jar.set(name, value, options));
        } catch {
          // Server Components are read-only. The proxy refreshes these cookies.
        }
      },
    },
  });
}
