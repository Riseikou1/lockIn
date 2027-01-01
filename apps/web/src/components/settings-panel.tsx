'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import { AISettings } from './ai-settings';
import { LogOut } from 'lucide-react';
import { type Profile } from '@/lib/api';
import { browserAuth } from '@/lib/auth-browser';
import { useResource } from '@/lib/use-resource';
import { useLocale } from '@/lib/locale';
import { ErrorState, Skeleton } from './states';
import { ThemePicker } from './theme';
import { Button } from './ui/button';

export function SettingsPanel() {
  const { t, output, selectOutput } = useLocale();
  const profile = useResource<Profile>('/me');
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function signOut() {
    setBusy(true);
    setError('');
    try {
      const result = await browserAuth().auth.signOut({ scope: 'local' });
      if (result.error) throw result.error;
      router.replace('/sign-in');
      router.refresh();
    } catch {
      setBusy(false);
      setError(t('Sign-out could not be completed. Try again.', '로그아웃하지 못했습니다. 다시 시도하세요.'));
    }
  }
  return <>
    <div className="page-title"><h1>{t('Settings', '설정')}</h1></div>
    <AISettings />
    <section className="settings-card" aria-labelledby="account-heading">
      <h2 id="account-heading">{t('Account', '계정')}</h2>
      {profile.error && <ErrorState message={profile.error} status={profile.status} onRetry={profile.refresh} />}
      {!profile.data && profile.loading && <Skeleton lines={2} />}
      {profile.data && <dl className="account-details">
        <div><dt>{t('Email', '이메일')}</dt><dd>{profile.data.email || t('No email shared', '공유된 이메일 없음')}</dd></div>
        <div><dt>{t('Sign-in method', '로그인 방식')}</dt><dd className="capitalize">{profile.data.provider || t('Unavailable', '없음')}</dd></div>
      </dl>}
      {error && <ErrorState message={error} />}
      <Button variant="secondary" disabled={busy} onClick={() => void signOut()}><LogOut aria-hidden size={17} /> {busy ? t('Signing out…', '로그아웃 중…') : t('Sign out', '로그아웃')}</Button>
    </section>
    <section className="settings-card" aria-labelledby="appearance-heading">
      <h2 id="appearance-heading">{t('Appearance', '화면')}</h2><ThemePicker />
    </section>
    <section className="settings-card" aria-labelledby="output-heading">
      <h2 id="output-heading">{t('AI response language', 'AI 응답 언어')}</h2>
      <label htmlFor="study-output">{t('Default language for chat and generated study materials', '채팅과 생성 학습 자료의 기본 언어')}</label>
      <select className="field" id="study-output" value={output} onChange={(event) => selectOutput(event.target.value === 'ko' ? 'ko' : 'en')}>
        <option value="en">English</option><option value="ko">한국어</option>
      </select>
    </section>
  </>;
}
