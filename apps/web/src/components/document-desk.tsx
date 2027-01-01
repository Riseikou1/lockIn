'use client';

import { useEffect, useState } from 'react';
import { Download, Layers, ListChecks, NotebookPen } from 'lucide-react';
import { downloadFile, errorText, materialContent, type Material } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import { locationText, type Preview } from '@/lib/knowledge';
import { limitation } from '@/lib/explanations';
import { useResource } from '@/lib/use-resource';
import { Button } from './ui/button';
import { ErrorState, Skeleton } from './states';
import { PageExplanations } from './learning/page-explanations';

const inline = new Set(['pdf', 'png', 'jpeg', 'jpg', 'webp', 'txt', 'md']);

export function DocumentDesk({ file, onGenerate, onProcess, processing, page }: {
  file: Material; onGenerate: (kind: 'notes' | 'quiz' | 'cards') => void; onProcess: () => void; processing: boolean; page?: number;
}) {
  const { t } = useLocale();
  const hasOriginal = inline.has(file.extension);
  const [view, setView] = useState<'original' | 'text' | 'explanations'>(hasOriginal ? 'original' : 'text');
  const [downloadError, setDownloadError] = useState('');
  const canStudy = file.processing?.has_preview && file.status === 'uploaded';
  return <section className="document-desk" aria-labelledby="document-title">
    <div className="learning-heading"><h1 id="document-title">{file.display_name}</h1>
      <Button variant="secondary" size="small" onClick={() => {
        setDownloadError('');
        void downloadFile(file.course_id, file.id, file.display_name).catch((cause: unknown) => setDownloadError(errorText(cause)));
      }}><Download size={16} aria-hidden /> {t('Download original', '원본 다운로드')}</Button>
    </div>
    {downloadError && <ErrorState message={downloadError} />}
    <div className="document-toolbar">
      {hasOriginal && <Button variant="ghost" size="small" aria-pressed={view === 'original'} onClick={() => setView('original')}>{t('Original', '원본')}</Button>}
      <Button variant="ghost" size="small" aria-pressed={view === 'text'} disabled={!canStudy} onClick={() => setView('text')}>{t('Extracted content', '추출된 내용')}</Button>
      <Button variant="ghost" size="small" aria-pressed={view === 'explanations'} disabled={!canStudy} onClick={() => setView('explanations')}>{t('Explanations', '설명')}</Button>
      <Button variant="ghost" size="small" disabled={!canStudy} onClick={() => onGenerate('notes')}><NotebookPen size={15} aria-hidden /> {t('Generate notes', '노트 생성')}</Button>
      <Button variant="ghost" size="small" disabled={!canStudy} onClick={() => onGenerate('cards')}><Layers size={15} aria-hidden /> {t('Generate flashcards', '플래시카드 생성')}</Button>
      <Button variant="ghost" size="small" disabled={!canStudy} onClick={() => onGenerate('quiz')}><ListChecks size={15} aria-hidden /> {t('Generate quiz', '퀴즈 생성')}</Button>
      {!canStudy && <Button variant="secondary" size="small" disabled={processing} onClick={onProcess}>
        {processing ? t('Extracting…', '추출 중…') : t('Extract text', '텍스트 추출')}</Button>}
    </div>
    {view === 'explanations' ? <PageExplanations file={file} original={(page) => <Original file={file} page={page} />} /> :
      view === 'original' ? <Original file={file} page={page} /> : canStudy ? <Extracted file={file} /> :
      <p className="quiet-state">{t('Process this file to read the extracted content.', '파일을 처리하면 추출된 내용을 읽을 수 있습니다.')}</p>}
  </section>;
}

function Original({ file, page }: { file: Material; page?: number }) {
  const { t } = useLocale();
  const [state, setState] = useState<{ src?: string; error?: boolean }>({});
  const [retry, setRetry] = useState(0);
  const { course_id: courseId, id, extension, media_type: mediaType } = file;
  useEffect(() => {
    const controller = new AbortController();
    let src: string | undefined;
    async function load() {
      try {
        const response = await materialContent(courseId, id, controller.signal);
        if (!response.ok) throw new Error('Original unavailable');
        const bytes = await response.arrayBuffer();
        if (controller.signal.aborted) return;
        const type = extension === 'md' || extension === 'txt' ? 'text/plain; charset=utf-8' : mediaType;
        src = URL.createObjectURL(new Blob([bytes], { type }));
        setState({ src });
      } catch {
        if (!controller.signal.aborted) setState({ error: true });
      }
    }
    void load();
    return () => { controller.abort(); if (src) URL.revokeObjectURL(src); };
  }, [courseId, id, extension, mediaType, retry]);
  if (state.error) return <ErrorState message={t('Could not load the original.', '원본을 불러올 수 없습니다.')}
    onRetry={() => { setState({}); setRetry((previous) => previous + 1); }} />;
  if (!state.src) return <Skeleton lines={2} />;
  return <iframe className="original-viewer" title={file.display_name} src={page ? `${state.src}#page=${page}` : state.src} referrerPolicy="no-referrer" />;
}

function Extracted({ file }: { file: Material }) {
  const { t } = useLocale();
  const [offset, setOffset] = useState(0);
  const content = useResource<Preview>(`/courses/${file.course_id}/files/${file.id}/preview?offset=${offset}`);
  const next = content.data?.next_offset;
  return <>
    {content.error && <ErrorState message={content.error} onRetry={content.refresh} />}
    {!content.data && content.loading && <Skeleton />}
    {content.data && <div className="document-preview" aria-label={t('Extracted content', '추출된 내용')}>
      {!!content.data.warnings.length && <details className="source-warnings"><summary>{t('Extraction limitations', '자료 추출 제한')}</summary>
        <ul>{content.data.warnings.map((warning) => <li key={warning}>{limitation(warning, t)}</li>)}</ul></details>}
      {content.data.blocks.length === 0 && <p>{t('No text was extracted. Use the original or enable images in AI Chat.',
        '추출된 텍스트가 없습니다. 원본을 열거나 AI 채팅에서 이미지 공유를 선택하세요.')}</p>}
      {content.data.blocks.map((block, index) => <div key={index} className={`document-block document-${block.kind}`}>
        <small>{locationText(block.locator)}</small>
        {block.kind === 'heading' ? <h3>{block.text}</h3> : <p>{block.text}</p>}
      </div>)}
      <div className="knowledge-controls">
        {offset > 0 && <Button variant="secondary" size="small" onClick={() => setOffset(Math.max(0, offset - 24))}>{t('Previous blocks', '이전 내용')}</Button>}
        {next != null && <Button variant="secondary" size="small" onClick={() => setOffset(next)}>{t('Next blocks', '다음 내용')}</Button>}
      </div>
    </div>}
  </>;
}
