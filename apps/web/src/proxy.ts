import { createServerClient } from '@supabase/ssr';
import { NextResponse, type NextRequest } from 'next/server';
import { authKey, authUrl, siteOrigin } from '@/lib/env';

export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  if (!authUrl || !authKey) return NextResponse.redirect(new URL('/sign-in', siteOrigin ?? request.url));
  const auth = createServerClient(authUrl, authKey, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (values) => {
        values.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        values.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });
  const { data, error } = await auth.auth.getClaims();
  if (!data?.claims.sub || data.claims.role !== 'authenticated' || data.claims.is_anonymous) {
    const destination = new URL('/sign-in', siteOrigin ?? request.url);
    if (error && error.status && error.status >= 500) destination.searchParams.set('error', 'unavailable');
    const redirect = NextResponse.redirect(destination);
    response.cookies.getAll().forEach((cookie) => redirect.cookies.set(cookie));
    response = redirect;
  }
  response.headers.set('Cache-Control', 'private, no-store');
  return response;
}

export const config = { matcher: ['/workspace/:path*'] };
