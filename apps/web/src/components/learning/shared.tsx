'use client';

import { useState } from 'react';
import { BookOpen, Download } from 'lucide-react';
import { api, downloadFile, errorText } from '@/lib/api';
import { locationText, type Evidence } from '@/lib/knowledge';
import type { Citation } from '@/lib/learning';
import { Button } from '../ui/button';

export function LearningError({ message }: { message?: string }) {
  return message ? <p role="alert" className="error-box">{message}</p> : null;
}

export function Citations({ courseId, citations, title = 'Supporting citations' }: {
  courseId: string; citations: Citation[]; title?: string;
}) {
  return citations.length > 0 && <div className="learning-citations" aria-label={title}>
    {citations.map((citation, index) => <CitationEntry key={`${citation.chunk_id}:${index}`} courseId={courseId} citation={citation} index={index} />)}
  </div>;
}

function CitationEntry({ courseId, citation, index }: { courseId: string; citation: Citation; index: number }) {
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
      : 'Source unavailable'}</summary>
    {!citation.available || state === 'unavailable'
      ? <p className="knowledge-muted">This excerpt is unavailable. The material may have changed or been removed.</p>
      : state === 'ready' ? <>
        <blockquote aria-label="Supporting excerpt">{citation.excerpt}</blockquote>
        <Button size="small" variant="ghost" onClick={() => {
          setError('');
          void downloadFile(courseId, citation.material_id).catch((cause: unknown) => setError(errorText(cause)));
        }}><Download size={15} aria-hidden /> Download source</Button>
        <LearningError message={error} />
      </> : <p role="status" className="knowledge-muted">Checking citation…</p>}
  </details>;
}
