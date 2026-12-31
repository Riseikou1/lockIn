'use client';

import { MessageCircle } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useState, type FormEvent } from 'react';
import { browserAuth } from '@/lib/auth-browser';
import { siteOrigin } from '@/lib/env';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

export function SignInForm({ localEmail }: { localEmail: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function oauth(provider: 'google' | 'custom:kakao') {
    setBusy(true);
    setError('');
    try {
      const { error } = await browserAuth().auth.signInWithOAuth({
        provider, options: { redirectTo: `${siteOrigin}/auth/callback`, ...(provider === 'custom:kakao' ? { scopes: 'profile_nickname' } : {}) },
      });
      if (error) throw error;
    } catch {
      setError('This provider could not start sign-in. Try again or choose a different method.');
      setBusy(false);
    }
  }

  async function emailSignIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      const { error } = await browserAuth().auth.signInWithPassword({ email: String(values.get('email')), password: String(values.get('password')) });
      if (error) throw error;
      router.replace('/workspace');
      router.refresh();
    } catch {
      setError('Sign-in failed. Check your local email and password and try again.');
      setBusy(false);
    }
  }

  return <>
    <div className="provider-buttons">
      <Button variant="secondary" disabled={busy} onClick={() => void oauth('google')}><span className="google-g" aria-hidden>G</span> Continue with Google</Button>
      <Button variant="secondary" disabled={busy} onClick={() => void oauth('custom:kakao')}><MessageCircle size={17} aria-hidden /> Continue with Kakao</Button>
    </div>
    {localEmail && <form onSubmit={emailSignIn} className="local-sign-in">
      <p className="signin-divider">Local development</p>
      <label htmlFor="email">Email</label><Input id="email" type="email" name="email" required autoComplete="email" />
      <label htmlFor="password">Password</label><Input id="password" type="password" name="password" required autoComplete="current-password" />
      <Button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in with email'}</Button>
    </form>}
    {error && <p className="error-box" role="alert">{error}</p>}
  </>;
}
