'use client';

import { useLocale } from '@/lib/locale';
import Link from 'next/link';
import { BookOpen } from 'lucide-react';

export function Brand({ href = '/' }: { href?: string }) {
  const { t } = useLocale();
  return <Link href={href} className="brand" aria-label={t('LockIn home', 'LockIn 홈')}>
    <span className="brand-mark"><BookOpen aria-hidden size={18} strokeWidth={1.8} /></span>
    <span>LockIn<span className="brand-period">.</span></span>
  </Link>;
}
