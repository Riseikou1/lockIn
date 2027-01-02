import { redirect } from 'next/navigation';
import { WorkspaceShell } from '@/components/workspace-shell';
import { serverAuth } from '@/lib/auth-server';
import { accountProfile } from '@/lib/account-profile';
import { AccountProvider } from '@/components/account-profile';
import { ResourceCacheProvider } from '@/components/resource-cache';

export default async function WorkspaceLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const auth = await serverAuth();
  if (!auth) redirect('/sign-in');
  const { data, error } = await auth.auth.getClaims();
  if (error?.status && error.status >= 500) redirect('/sign-in?error=unavailable');
  const claims = data?.claims;
  if (!claims?.sub || claims.role !== 'authenticated' || claims.is_anonymous) redirect('/sign-in');
  const profile = accountProfile({ id: claims.sub, email: claims.email,
    app_metadata: claims.app_metadata ?? {}, user_metadata: claims.user_metadata ?? {} });
  return <AccountProvider initial={profile} key={profile.id}><ResourceCacheProvider>
    <WorkspaceShell>{children}</WorkspaceShell>
  </ResourceCacheProvider></AccountProvider>;
}
