'use client';

import { useEffect, useId, useRef } from 'react';
import { useLocale } from '@/lib/locale';
import { X } from 'lucide-react';
import { Button } from './ui/button';

export function Dialog({ title, description, onClose, busy, children }: Readonly<{
  title: string; description?: string; onClose: () => void; busy?: boolean; children: React.ReactNode;
}>) {
  const { t } = useLocale();
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const node = ref.current;
    node?.showModal();
    return () => node?.close();
  }, []);
  return <dialog ref={ref} className="dialog" aria-labelledby={`${id}-title`} aria-describedby={description ? `${id}-desc` : undefined}
    onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}>
    <div className="dialog-head"><h2 id={`${id}-title`}>{title}</h2>
      <Button variant="ghost" size="icon" disabled={busy} onClick={onClose} aria-label={t('Close dialog', '대화 상자 닫기')}><X size={18} aria-hidden /></Button>
    </div>
    <div className="dialog-body">
      {description && <p id={`${id}-desc`} className="dialog-description">{description}</p>}
      {children}
    </div>
  </dialog>;
}
