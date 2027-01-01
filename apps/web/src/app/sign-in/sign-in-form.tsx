'use client';

import { MessageCircle } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useState, type FormEvent } from 'react';
import { browserAuth } from '@/lib/auth-browser';
import { siteOrigin } from '@/lib/env';
import { useLocale } from '@/lib/locale';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

export function SignInForm({ localEmail }: { localEmail: boolean }) {
  const { t } = useLocale();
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
      setError(t('This provider could not start sign-in. Try again.', '로그인을 시작하지 못했습니다. 다시 시도하세요.'));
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
      setError(t('Sign-in failed. Check your email and password.', '로그인에 실패했습니다. 이메일과 비밀번호를 확인하세요.'));
      setBusy(false);
    }
  }

  return <>
    <div className="provider-buttons">
      <Button variant="secondary" disabled={busy} onClick={() => void oauth('google')}><span className="google-g" aria-hidden>G</span> {t('Continue with Google', 'Google로 계속하기')}</Button>
      <Button variant="secondary" disabled={busy} onClick={() => void oauth('custom:kakao')}><MessageCircle size={17} aria-hidden /> {t('Continue with Kakao', '카카오로 계속하기')}</Button>
    </div>
    {localEmail && <form onSubmit={emailSignIn} className="local-sign-in">
      <p className="signin-divider">{t('Local development', '로컬 개발')}</p>
      <label htmlFor="email">{t('Email', '이메일')}</label><Input id="email" type="email" name="email" required autoComplete="email" />
      <label htmlFor="password">{t('Password', '비밀번호')}</label><Input id="password" type="password" name="password" required autoComplete="current-password" />
      <Button type="submit" disabled={busy}>{busy ? t('Signing in…', '로그인 중…') : t('Sign in with email', '이메일로 로그인')}</Button>
    </form>}
    {error && <p className="error-box" role="alert">{error}</p>}
  </>;
}
