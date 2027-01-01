'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { BookOpen, Folder, House, Languages, Menu, MessageCircle, Settings2 } from 'lucide-react';
import { useLocale } from '@/lib/locale';
import { Brand } from './brand';

const links = [
  { href: '/workspace', name: 'Home', ko: '홈', icon: House },
  { href: '/workspace/courses', name: 'My Library', ko: '내 자료실', icon: Folder },
  { href: '/workspace/chat', name: 'AI Chat', ko: 'AI 채팅', icon: MessageCircle },
  { href: '/workspace/study', name: 'Study Tools', ko: '학습 도구', icon: BookOpen },
  { href: '/workspace/settings', name: 'Settings', ko: '설정', icon: Settings2 },
];

export function WorkspaceShell({ email, children }: Readonly<{ email: string | null; children: React.ReactNode }>) {
  const pathname = usePathname();
  const { language, select, t } = useLocale();
  const activePath = /^\/workspace\/(notes|practice|flashcards|mistakes|progress)(\/|$)/.test(pathname) ? '/workspace/study' : pathname;
  const current = links.findLast(({ href }) => activePath === href || activePath.startsWith(`${href}/`)) ?? links[0];
  const initial = email?.trim()[0]?.toUpperCase() ?? 'A';
  return <div className="workspace-shell">
    <aside className="workspace-sidebar">
      <div className="sidebar-brand"><Brand href="/workspace" /></div>
      <nav aria-label={t('Workspace', '학습 공간')} className="workspace-nav">
        {links.map(({ href, name, ko, icon: Icon }) => <Link key={href} href={href} aria-current={current.href === href ? 'page' : undefined}>
          <Icon size={18} strokeWidth={1.75} aria-hidden /><span>{t(name, ko)}</span>
        </Link>)}
      </nav>

    </aside>
    <div className="workspace-body">
      <header className="workspace-topbar">
        <span className="desktop-section"><strong>{t(current.name, current.ko)}</strong></span>
        <span className="mobile-brand"><Brand href="/workspace" /></span>
        <div className="header-actions">
          <label className="language-select"><Languages size={17} aria-hidden />
            <select value={language} aria-label={t('Interface language', '화면 언어')} onChange={(event) => select(event.target.value === 'ko' ? 'ko' : 'en')}>
              <option value="en">English</option><option value="ko">한국어</option>
            </select>
          </label>
          <Link className="account-link" href="/workspace/settings" aria-label={t('Account settings', '계정 설정')}>
            <span className="avatar" aria-hidden>{initial}</span><span>{email ?? t('My account', '내 계정')}</span>
          </Link>
          <details className="mobile-workspace-menu" key={pathname}>
            <summary aria-label={t('Workspace menu', '학습 공간 메뉴')}><Menu size={20} aria-hidden /></summary>
            <nav aria-label={t('Workspace', '학습 공간')}>
              {links.map(({ href, name, ko, icon: Icon }) => <Link key={href} href={href} aria-current={current.href === href ? 'page' : undefined}>
                <Icon size={17} aria-hidden /> {t(name, ko)}
              </Link>)}
            </nav>
          </details>
        </div>
      </header>
      <main id="main-content" className="workspace-main">{children}</main>
    </div>
  </div>;
}
