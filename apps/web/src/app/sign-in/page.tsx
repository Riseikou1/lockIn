import Link from 'next/link';
import { ArrowLeft, BookOpen, LockKeyhole } from 'lucide-react';
import { Brand } from '@/components/brand';
import { appConfigured, localEmailEnabled } from '@/lib/env';
import { SignInForm } from './sign-in-form';

export const metadata = { title: 'Sign in' };

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const { error } = await searchParams;
  return <div className="public-page sign-in-page">
    <header className="public-header public-width"><Brand /><Link href="/" className="public-nav-link"><ArrowLeft size={16} aria-hidden /> Back to home</Link></header>
    <main id="main-content" className="public-width sign-in-layout">
      <div className="sign-in-intro">
        <BookOpen size={36} strokeWidth={1.3} aria-hidden />
        <h1>Make space<br />for study.</h1>
        <p>A calm place to return to your courses and the materials you’re working with.</p>
      </div>
      <section className="sign-in-card" aria-labelledby="sign-in-heading">
        <h2 id="sign-in-heading">Sign in to AI Buddy</h2>
        <p>Open your private study workspace.</p>
        {error === 'callback' && <p role="alert" className="error-box">Sign-in could not be completed. Try the provider again.</p>}
        {error === 'unavailable' && <p role="alert" className="error-box">Sign-in is temporarily unavailable. Try again shortly.</p>}
        {appConfigured ? <SignInForm localEmail={localEmailEnabled} /> : <p role="alert" className="error-box">Sign-in needs the web environment settings. See the project setup guide.</p>}
        <p className="sign-in-privacy"><LockKeyhole size={15} aria-hidden /> Your course files stay private.</p>
      </section>
    </main>
  </div>;
}
