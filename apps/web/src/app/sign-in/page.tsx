import { appConfigured, localEmailEnabled } from '@/lib/env';
import { SignInSurface } from './sign-in-form';

export const metadata = { title: 'Sign in' };

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const { error } = await searchParams;
  return <SignInSurface error={error} configured={appConfigured} localEmail={localEmailEnabled} />;
}
