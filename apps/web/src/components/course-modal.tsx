'use client';

import { useState } from 'react';
import { errorText } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import { Dialog } from './dialog';
import { Button } from './ui/button';

export function DeleteModal({ title, description, action, onClose, onSettled }: {
  title: string; description: string; action: () => Promise<void>; onClose: () => void; onSettled?: () => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function confirm() {
    setBusy(true);
    setError('');
    try {
      await action();
      onClose();
    } catch (error) { setError(errorText(error)); }
    finally { setBusy(false); onSettled?.(); }
  }
  return <Dialog title={title} description={description} onClose={onClose} busy={busy}>
    {error && <p className="error-box" role="alert">{error}</p>}
    <div className="dialog-actions">
      <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel', '취소')}</Button>
      <Button variant="danger" disabled={busy} onClick={() => void confirm()}>{busy ? t('Deleting…', '삭제 중…') :
        error ? t('Retry deletion', '삭제 재시도') : t('Confirm deletion', '삭제 확인')}</Button>
    </div>
  </Dialog>;
}
