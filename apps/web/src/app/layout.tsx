import type { Metadata } from 'next';
import { cookies } from 'next/headers';
import { LocaleProvider } from '@/lib/locale';
import '@fontsource-variable/dm-sans';
import '@fontsource/instrument-serif/400.css';
import './globals.css';

export const metadata: Metadata = {
  title: { default: 'LockIn — Your study workspace', template: '%s · LockIn' },
  description: 'A private academic workspace for your university courses and study materials.',
};

const themeScript = "try{const t=localStorage.getItem('ai-buddy-theme');if(t==='dark'||t==='light')document.documentElement.dataset.theme=t}catch{}";

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const preferences = await cookies();
  const language = preferences.get('lockin-language')?.value === 'ko' ? 'ko' : 'en';
  const output = preferences.get('lockin-output-language')?.value === 'ko' ? 'ko' : 'en';
  return <html lang={language} suppressHydrationWarning>
    <head><script dangerouslySetInnerHTML={{ __html: themeScript }} /></head>
    <body><LocaleProvider initial={language} initialOutput={output}>
      <a href="#main-content" className="skip-link">{language === 'ko' ? '본문 바로가기' : 'Skip to content'}</a>{children}
    </LocaleProvider></body>
  </html>;
}
