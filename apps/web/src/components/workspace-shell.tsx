'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { BookOpen, LayoutGrid, Settings2, ShieldCheck } from 'lucide-react';
import { Brand } from './brand';

const links = [
  { href: '/workspace', name: 'Overview', icon: LayoutGrid },
  { href: '/workspace/courses', name: 'Courses', icon: BookOpen },
  { href: '/workspace/settings', name: 'Settings', icon: Settings2 },
];

export function WorkspaceShell({ email, children }: Readonly<{ email: string | null; children: React.ReactNode }>) {
  const pathname = usePathname();
  const current = links.findLast(({ href }) => pathname === href || pathname.startsWith(`${href}/`)) ?? links[0];
  const initial = email?.trim()[0]?.toUpperCase() ?? 'A';
  return <div className="workspace-shell">
    <aside className="workspace-sidebar">
      <div className="sidebar-brand"><Brand href="/workspace" /></div>
      <nav aria-label="Workspace" className="workspace-nav">
        {links.map(({ href, name, icon: Icon }) => <Link key={href} href={href} aria-current={current.href === href ? 'page' : undefined}>
          <Icon size={19} strokeWidth={1.75} aria-hidden /><span>{name}</span>
        </Link>)}
      </nav>
      <div className="sidebar-foot"><ShieldCheck size={17} aria-hidden /> Private workspace</div>
    </aside>
    <div className="workspace-body">
      <header className="workspace-topbar">
        <span className="desktop-section">Workspace <span aria-hidden> / </span> <strong>{current.name}</strong></span>
        <span className="mobile-brand"><Brand href="/workspace" /></span>
        <Link className="account-link" href="/workspace/settings" aria-label="Account settings">
          <span className="avatar" aria-hidden>{initial}</span><span>{email ?? 'My account'}</span>
        </Link>
      </header>
      <main id="main-content" className="workspace-main">{children}</main>
    </div>
  </div>;
}
