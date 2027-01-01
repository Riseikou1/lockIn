'use client';

import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { AlertCircle } from 'lucide-react';
import { Button } from './ui/button';
import { useLocale } from '@/lib/locale';

export function ErrorState({ message, onRetry, status, requestId }: { message: string; onRetry?: () => void; status?: number; requestId?: string }) {
  const { t } = useLocale();
  return <div className="error-box state-error" role="alert">
    <AlertCircle size={17} aria-hidden /><span>{status === 503 ? t('The workspace service is temporarily unavailable.', '학습 공간 서비스를 일시적으로 사용할 수 없습니다.') : message}
      {requestId && <small className="request-reference">{t('Request ID', '요청 ID')} {requestId}</small>}</span>
    {status === 401 ? <Link href="/sign-in" className="text-link">{t('Sign in', '로그인')}</Link>
      : onRetry && <Button size="small" variant="secondary" onClick={onRetry}>{t('Retry', '다시 시도')}</Button>}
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
  const { t } = useLocale();
  return <div className="skeleton-wrap" role="status" aria-label={t('Loading workspace data', '학습 공간을 불러오는 중')}>
    {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton" />)}
  </div>;
}
