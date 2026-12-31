import { NextResponse, type NextRequest } from 'next/server';
import { serverAuth } from '@/lib/auth-server';
import { siteOrigin } from '@/lib/env';

export async function GET(request: NextRequest) {
  if (!siteOrigin) return new NextResponse('The sign-in callback has not been configured.', { status: 503 });
  const code = request.nextUrl.searchParams.get('code');
  const auth = await serverAuth();
  if (code && auth) {
    const { error } = await auth.auth.exchangeCodeForSession(code);
    if (!error) return NextResponse.redirect(new URL('/workspace', siteOrigin), { headers: { 'Cache-Control': 'no-store' } });
  }
  return NextResponse.redirect(new URL('/sign-in?error=callback', siteOrigin), { headers: { 'Cache-Control': 'no-store' } });
}
