'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { ChevronDown, LogOut, Settings2 } from 'lucide-react';
import { browserAuth } from '@/lib/auth-browser';
import { accountProfile, providerName, type AccountProfile } from '@/lib/account-profile';
import { useLocale } from '@/lib/locale';
import { Button } from './ui/button';

const Account = createContext<AccountProfile | null>(null);
export function useAccount() { return useContext(Account); }

export function AccountProvider({ initial, children }: { initial: AccountProfile; children: React.ReactNode }) {
  const [profile, setProfile] = useState(initial);
  const [active, setActive] = useState(true);
  const router = useRouter();
  useEffect(() => {
    const auth = browserAuth().auth;
    const { data: { subscription } } = auth.onAuthStateChange((event, session) => {
      if (session?.user) {
        if (session.user.id !== initial.id) {
          // A new account gets a new layout and a separate in-memory resource cache.
          setActive(false);
          window.location.replace('/workspace');
          return;
        }
        setProfile(accountProfile(session.user));
      } else if (event === 'SIGNED_OUT') {
        setActive(false);
        router.replace('/sign-in');
        router.refresh();
      }
    });
    return () => subscription.unsubscribe();
  }, [initial.id, router]);
  return <Account.Provider value={profile}>{active ? children : null}</Account.Provider>;
}

export function ProfileAvatar({ profile, large = false }: { profile: AccountProfile; large?: boolean }) {
  const [failed, setFailed] = useState<string | null>(null);
  return <span className={`avatar${large ? ' avatar-large' : ''}`} aria-hidden>
    {profile.avatar && failed !== profile.avatar
      ? <Image src={profile.avatar} alt="" width={large ? 56 : 32} height={large ? 56 : 32} unoptimized
          referrerPolicy="no-referrer" onError={() => setFailed(profile.avatar)} />
      : (profile.name ?? profile.email ?? 'A').slice(0, 1).toUpperCase()}
  </span>;
}

export function AccountMenu() {
  const profile = useAccount();
  const { t } = useLocale();
  const menu = useRef<HTMLDetailsElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (menu.current && !menu.current.contains(event.target as Node)) menu.current.open = false;
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && menu.current?.open) {
        menu.current.open = false;
        menu.current.querySelector('summary')?.focus();
      }
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', escape); };
  }, []);
  if (!profile) return null;
  return <details className="account-menu" ref={menu}>
    <summary className="account-link" aria-label={t('Open account menu', '계정 메뉴 열기')}>
      <ProfileAvatar profile={profile} /><span className="account-name">{profile.name ?? profile.email ?? t('My account', '내 계정')}</span>
      <ChevronDown size={14} aria-hidden />
    </summary>
    <div className="account-popover">
      <div className="account-summary"><ProfileAvatar profile={profile} large />
        <div><strong>{profile.name ?? t('My account', '내 계정')}</strong>
          {profile.email && <small>{profile.email}</small>}
          <small>{t('Signed in with', '로그인 제공자')} {providerName(profile.provider)}</small></div>
      </div>
      <Link href="/workspace/settings" prefetch onClick={() => { if (menu.current) menu.current.open = false; }}>
        <Settings2 size={17} aria-hidden /> {t('Account settings', '계정 설정')}</Link>
      <Button variant="ghost" disabled={busy} onClick={async () => {
        setBusy(true); setError('');
        try {
          const { error } = await browserAuth().auth.signOut({ scope: 'local' });
          if (error) throw error;
        } catch { setBusy(false); setError(t('Sign-out could not be completed. Try again.', '로그아웃하지 못했습니다. 다시 시도하세요.')); }
      }}><LogOut size={17} aria-hidden /> {busy ? t('Signing out…', '로그아웃 중…') : t('Sign out', '로그아웃')}</Button>
      {error && <p role="alert" className="danger-text">{error}</p>}
    </div>
  </details>;
}
