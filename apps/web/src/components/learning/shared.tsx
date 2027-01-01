'use client';

import { useLocale } from '@/lib/locale';

import { useState } from 'react';
import { BookOpen, Download } from 'lucide-react';
import { api, downloadFile, errorText } from '@/lib/api';
import { locationText, type Evidence } from '@/lib/knowledge';
import type { Citation } from '@/lib/learning';
import { Button } from '../ui/button';

export function LearningError({ message }: { message?: string }) {
  return message ? <p role="alert" className="error-box">{message}</p> : null;
}

export function Citations({ courseId, citations, title }: {
  courseId: string; citations: Citation[]; title?: string;
}) {
  const { t } = useLocale();
  return citations.length > 0 && <div className="learning-citations" aria-label={title ?? t('Supporting citations', '참고 자료')}>
    {citations.map((citation, index) => <CitationEntry key={`${citation.chunk_id}:${index}`} courseId={courseId} citation={citation} index={index} />)}
  </div>;
}

function CitationEntry({ courseId, citation, index }: { courseId: string; citation: Citation; index: number }) {
  const { t } = useLocale();
  const [state, setState] = useState<'idle' | 'loading' | 'ready' | 'unavailable'>('idle');
  const [error, setError] = useState('');

  async function verify() {
    setState('loading');
    try {
      const row = await api<Evidence>(`/courses/${courseId}/knowledge/evidence/${citation.chunk_id}`);
      setState(row.revision_id === citation.revision_id && row.material_id === citation.material_id ? 'ready' : 'unavailable');
    } catch {
      setState('unavailable');
    }
  }

  return <details onToggle={(event) => { if (event.currentTarget.open && citation.available) void verify(); }}>
    <summary><BookOpen size={15} aria-hidden /> {index + 1}. {citation.available
      ? [citation.filename, citation.locator && locationText(citation.locator)].filter(Boolean).join(' · ')
      : t('Source unavailable', '자료를 사용할 수 없음')}</summary>
    {!citation.available || state === 'unavailable'
      ? <p className="knowledge-muted">{t('This excerpt is unavailable. The material may have changed or been removed.', '이 발췌문을 열 수 없습니다. 자료가 변경되었거나 삭제되었습니다.')}</p>
      : state === 'ready' ? <>
        <blockquote aria-label={t('Supporting excerpt', '원문 발췌')}>{citation.excerpt}</blockquote>
        <Button size="small" variant="ghost" onClick={() => {
          setError('');
          void downloadFile(courseId, citation.material_id, citation.filename ?? undefined).catch((cause: unknown) => setError(errorText(cause)));
        }}><Download size={15} aria-hidden /> {t('Download source', '원본 다운로드')}</Button>
        <LearningError message={error} />
      </> : <p role="status" className="knowledge-muted">{t('Checking citation…', '참고 자료 확인 중…')}</p>}
  </details>;
}
