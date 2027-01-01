'use client';

import { useState } from 'react';
import { api, errorText } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { Dialog } from './dialog';
import { Button } from './ui/button';
import { ErrorState } from './states';

type FileEntry = { id: string; display_name: string; course_id: string };
type Pending = { files: FileEntry[]; folders: { id: string; title: string }[] };

async function removeFolder(folder: string, ids: string[]) {
  let result: { complete: boolean };
  do {
    result = await api(`/folders/${folder}/deletion`, { method: 'POST', body: { file_ids: ids } });
  } while (!result.complete);
}

export function FolderDeleteDialog({ course, onClose, onFinished }: { course: string; onClose: () => void; onFinished: () => void }) {
  const { t } = useLocale();
  const manifest = useResource<FileEntry[]>(`/folders/${course}/deletion`);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  return <Dialog title={t('Permanently delete this folder?', '폴더를 영구 삭제할까요?')}
    onClose={onClose} busy={busy}
    description={t('This deletes the folder, its subfolders, and the files listed below. Notes, practice history, and conversations are kept.',
      '이 폴더와 하위 폴더, 아래 목록의 파일을 영구 삭제합니다. 노트, 연습 기록과 대화는 유지됩니다.')}>
    {manifest.loading && <p>{t('Checking folder contents…', '폴더 내용을 확인 중…')}</p>}
    {manifest.error && <ErrorState message={manifest.error} onRetry={manifest.refresh} />}
    {error && <ErrorState message={error} />}
    {manifest.data && <><p>{t(`${manifest.data.length} files`, `파일 ${manifest.data.length}개`)}</p>
      <ul className="delete-manifest">{manifest.data.map((file) => <li key={file.id}>{file.display_name}</li>)}</ul></>}
    <div className="dialog-actions">
      <Button variant="secondary" onClick={onClose} disabled={busy}>{t('Cancel', '취소')}</Button>
      <Button variant="danger" disabled={busy || !manifest.data || !!manifest.error || manifest.loading} onClick={() => void (async () => {
        setBusy(true); setError('');
        try { await removeFolder(course, manifest.data!.map((item) => item.id)); onClose(); onFinished(); }
        catch (cause) { setError(errorText(cause)); manifest.refresh(); }
        finally { setBusy(false); }
      })()}>{busy ? t('Deleting…', '삭제 중…') : t('Confirm deletion', '삭제 확인')}</Button>
    </div>
  </Dialog>;
}

export function PendingDeletions({ changed }: { changed: () => void }) {
  const { t } = useLocale();
  const pending = useResource<Pending>('/library/deletions');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  async function retry(id: string, file?: FileEntry) {
    setBusy(id); setError('');
    try {
      if (file) await api(`/courses/${file.course_id}/files/${id}`, { method: 'DELETE' });
      else await removeFolder(id, []);
      pending.refresh(); changed();
    } catch (cause) { setError(errorText(cause)); } finally { setBusy(''); }
  }
  if (!pending.data || !pending.data.files.length && !pending.data.folders.length) return null;
  return <section className="pending-deletions"><h2>{t('Pending deletions', '삭제 대기 중')}</h2>
    {error && <ErrorState message={error} />}
    {[...pending.data.files.map((file) => ({ id: file.id, title: file.display_name, file })),
      ...pending.data.folders.map((folder) => ({ ...folder, file: undefined }))].map(({ id, title, file }) =>
      <div key={id}><span>{title}</span><Button size="small" variant="secondary" disabled={!!busy}
        onClick={() => void retry(id, file)}>{t('Retry deletion', '삭제 재시도')}</Button></div>)}
  </section>;
}
