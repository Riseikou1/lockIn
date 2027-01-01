import Link from 'next/link';
import { cookies } from 'next/headers';
import { ArrowLeft, BookOpen, LockKeyhole } from 'lucide-react';
import { Brand } from '@/components/brand';
import { appConfigured, localEmailEnabled } from '@/lib/env';
import { SignInForm } from './sign-in-form';

export const metadata = { title: 'Sign in' };

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const { error } = await searchParams;
  const korean = (await cookies()).get('lockin-language')?.value === 'ko';
  const t = (english: string, ko: string) => korean ? ko : english;
  return <div className="public-page sign-in-page">
    <header className="public-header public-width"><Brand /><Link href="/" className="public-nav-link"><ArrowLeft size={16} aria-hidden /> {t('Back to home', '홈으로 돌아가기')}</Link></header>
    <main id="main-content" className="public-width sign-in-layout">
      <div className="sign-in-intro">
        <BookOpen size={36} strokeWidth={1.3} aria-hidden />
        <h1>{korean ? '나만의 학습 공간' : <>Make space<br />for study.</>}</h1>
        <p>{t('Open your folders, notes, and study materials.', '폴더, 노트 및 학습 자료를 열어보세요.')}</p>
      </div>
      <section className="sign-in-card" aria-labelledby="sign-in-heading">
        <h2 id="sign-in-heading">{t('Sign in to LockIn', 'LockIn 로그인')}</h2>
        {error === 'callback' && <p role="alert" className="error-box">{t('Sign-in could not be completed. Try again.', '로그인에 실패했습니다. 다시 시도하세요.')}</p>}
        {error === 'unavailable' && <p role="alert" className="error-box">{t('Sign-in is temporarily unavailable.', '로그인 서비스를 일시적으로 사용할 수 없습니다.')}</p>}
        {appConfigured ? <SignInForm localEmail={localEmailEnabled} /> : <p role="alert" className="error-box">{t('Sign-in needs the web environment settings.', '로그인에 웹 환경 설정이 필요합니다.')}</p>}
        <p className="sign-in-privacy"><LockKeyhole size={15} aria-hidden /> {t('Your files stay private.', '파일은 비공개로 저장됩니다.')}</p>
      </section>
    </main>
  </div>;
}
