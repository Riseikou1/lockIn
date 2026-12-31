'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import { LogOut } from 'lucide-react';
import { type Profile } from '@/lib/api';
import { browserAuth } from '@/lib/auth-browser';
import { useResource } from '@/lib/use-resource';
import { ErrorState, Skeleton } from './states';
import { ThemePicker } from './theme';
import { Button } from './ui/button';

export function SettingsPanel() {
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
      setError('Sign-out could not be completed. Try again.');
    }
  }
  return <>
    <div className="page-title"><div><h1>Settings</h1><p>Manage your account and workspace appearance.</p></div></div>
    <section className="settings-card" aria-labelledby="account-heading">
      <h2 id="account-heading">Account</h2>
      {profile.error && <ErrorState message={profile.error} status={profile.status} onRetry={profile.refresh} />}
      {!profile.data && profile.loading && <Skeleton lines={2} />}
      {profile.data && <dl className="account-details">
        <div><dt>Email</dt><dd>{profile.data.email || 'No email shared'}</dd></div>
        <div><dt>Sign-in method</dt><dd className="capitalize">{profile.data.provider || 'Unavailable'}</dd></div>
      </dl>}
      {error && <ErrorState message={error} />}
      <Button variant="secondary" disabled={busy} onClick={() => void signOut()}><LogOut aria-hidden size={17} /> {busy ? 'Signing out…' : 'Sign out'}</Button>
    </section>
    <section className="settings-card" aria-labelledby="appearance-heading">
      <h2 id="appearance-heading">Appearance</h2><p>Choose a color theme for this browser.</p><ThemePicker />
    </section>
  </>;
}
