import type { Metadata } from 'next';
import '@fontsource-variable/dm-sans';
import '@fontsource/instrument-serif/400.css';
import './globals.css';

export const metadata: Metadata = {
  title: { default: 'AI Buddy — Your study workspace', template: '%s · AI Buddy' },
  description: 'A private academic workspace for your university courses and study materials.',
};

const themeScript = "try{const t=localStorage.getItem('ai-buddy-theme');if(t==='dark'||t==='light')document.documentElement.dataset.theme=t}catch{}";

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" suppressHydrationWarning>
    <head><script dangerouslySetInnerHTML={{ __html: themeScript }} /></head>
    <body><a href="#main-content" className="skip-link">Skip to content</a>{children}</body>
  </html>;
}
