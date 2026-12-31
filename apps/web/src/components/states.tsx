import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { AlertCircle } from 'lucide-react';
import { Button } from './ui/button';

export function ErrorState({ message, onRetry, status }: { message: string; onRetry?: () => void; status?: number }) {
  return <div className="error-box state-error" role="alert">
    <AlertCircle size={17} aria-hidden /><span>{message}</span>
    {status === 401 ? <Link href="/sign-in" className="text-link">Sign in</Link>
      : onRetry && <Button size="small" variant="secondary" onClick={onRetry}>Retry</Button>}
  </div>;
}

export function EmptyState({ icon: Icon, title, description, children }: Readonly<{
  icon: LucideIcon; title: string; description: string; children?: React.ReactNode;
}>) {
  return <div className="empty-state">
    <span className="empty-icon"><Icon size={23} strokeWidth={1.55} aria-hidden /></span>
    <h3>{title}</h3><p>{description}</p>{children}
  </div>;
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return <div className="skeleton-wrap" role="status" aria-label="Loading workspace data">
    {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton" />)}
  </div>;
}
