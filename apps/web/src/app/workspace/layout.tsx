import { redirect } from 'next/navigation';
import { WorkspaceShell } from '@/components/workspace-shell';
import { serverAuth } from '@/lib/auth-server';

export default async function WorkspaceLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const auth = await serverAuth();
  if (!auth) redirect('/sign-in');
  const { data: { user }, error } = await auth.auth.getUser();
  if (error?.status && error.status >= 500) redirect('/sign-in?error=unavailable');
  if (!user || user.is_anonymous) redirect('/sign-in');
  return <WorkspaceShell email={user.email ?? null}>{children}</WorkspaceShell>;
}
