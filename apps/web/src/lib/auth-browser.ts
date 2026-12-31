'use client';

import { createBrowserClient } from '@supabase/ssr';
import { authUrl, authKey } from '@/lib/env';

export function browserAuth() {
  if (!authUrl || !authKey) throw new Error('Sign-in is not configured.');
  return createBrowserClient(authUrl, authKey);
}
