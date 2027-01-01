'use client';

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Download, Sparkles } from 'lucide-react';
import { api, errorText, formatDate, type Material } from '@/lib/api';
import { limitation, sections, sourceLabel, unitState, type ExplanationBatch, type ExplanationCatalog,
  type ExplanationJob, type ExplanationOptions, type ExplanationUnit } from '@/lib/explanations';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { Button } from '../ui/button';
import { ErrorState, Skeleton } from '../states';

export function PageExplanations({ file, original }: { file: Material; original: (page: number) => ReactNode }) {
  const { t, output } = useLocale();
  const base = `/courses/${file.course_id}/files/${file.id}/explanations`;
  const catalog = useResource<ExplanationCatalog>(`${base}/catalog`);
  const jobs = useResource<ExplanationJob[]>(base);
  const [active, setActive] = useState('');
  const id = active || jobs.data?.[0]?.id;
  const resource = useResource<ExplanationBatch>(id ? `${base}/${id}` : null);
  const batch = resource.data;
  const [selection, setSelection] = useState<number[] | null>(null);
  const [selectedUnit, setSelectedUnit] = useState<number>();
  const [view, setView] = useState<'explanation' | 'combined' | 'split'>('explanation');
  const [consent, setConsent] = useState(false);
  const [action, setAction] = useState('');
  const [error, setError] = useState('');
  const retry = useRef<{ signature: string; id: string } | undefined>(undefined);
  const units = catalog.data?.units ?? [];
  const finished = batch?.units.filter(({ status }) => status === 'ready').length ?? 0;
  const unavailable = batch?.units.filter(({ status }) => status === 'unavailable').length ?? 0;
  const failed = batch?.units.filter(({ status }) => ['failed', 'canceled'].includes(status)).length ?? 0;
  const pending = Boolean(batch?.units.some(({ status }) => status === 'queued' || status === 'working'));
  const unit = batch?.units.find(({ ordinal }) => ordinal === selectedUnit) ?? batch?.units[0];
  const sameRevision = batch && batch.revision_id === catalog.data?.revision_id;
  const isPdf = file.extension === 'pdf';
  const refresh = resource.refresh;

  const execution = useRef<AbortController | null>(null);
  useEffect(() => () => { execution.current?.abort(); }, []);

  async function process(next: ExplanationBatch) {
    const controller = new AbortController();
    execution.current = controller;
    setAction('generate');
    try {
      let batch = next;
      while (batch.status === 'active' && batch.units.some(({ status }) => status === 'queued' || status === 'working')) {
        batch = await api<ExplanationBatch>(`${base}/${batch.id}/step`, {
          method: 'POST', body: { consent }, signal: controller.signal,
        });
        refresh();
        if (batch.units.some(({ status, error_code }) => status === 'failed' &&
          ['provider_key_rejected', 'provider_rate_limit', 'ai_busy', 'byok_required'].includes(error_code ?? ''))) break;
      }
    } catch (cause) { if (!controller.signal.aborted) setError(errorText(cause)); }
    finally { execution.current = null; setAction(''); refresh(); jobs.refresh(); }
  }

  async function start(settings: ExplanationOptions) {
    setError('');
    setAction('start');
    const signature = JSON.stringify(settings);
    if (retry.current?.signature !== signature) retry.current = { signature, id: crypto.randomUUID() };
    try {
      const next = await api<ExplanationBatch>(base, { method: 'POST', body: { ...settings, consent, request_id: retry.current.id } });
      retry.current = undefined;
      setActive(next.id);
      setSelectedUnit(next.units[0]?.ordinal);
      jobs.refresh();
      await process(next);
    } catch (cause) { setError(errorText(cause)); }
    finally { setAction(''); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    await start({ language: form.get('language') === 'ko' ? 'ko' : 'en',
      detail: form.get('detail') as ExplanationOptions['detail'], units: selection, force: false, vision: form.get('vision') === 'on' });
  }

  async function change(command: 'pause' | 'resume' | 'cancel') {
    setAction(command);
    setError('');
    try {
      if (command !== 'resume') execution.current?.abort();
      const next = await api<ExplanationBatch>(`${base}/${id}`, { method: 'PUT', body: { action: command } });
      refresh(); jobs.refresh();
      if (command === 'resume') await process(next);
    }
    catch (cause) { setError(errorText(cause)); }
    finally { setAction(''); }
  }

  async function exportPdf() {
    if (!batch) return;
    setAction('export');
    setError('');
    try {
      const { exportExplanationPdf } = await import('@/lib/explanation-pdf');
      await exportExplanationPdf(file, batch);
    } catch (cause) { setError(cause instanceof Error ? cause.message : errorText(cause)); }
    finally { setAction(''); }
  }

  return <section className="page-explanations" aria-labelledby="page-explanations-heading">
    <div className="learning-heading"><h3 id="page-explanations-heading">{t('Page and section explanations', '페이지 및 섹션 설명')}</h3></div>
    <p className="knowledge-muted">{t('Source', '분석 자료')} · {file.display_name}</p>
    {catalog.error && <ErrorState message={catalog.error} onRetry={catalog.refresh} />}
    {jobs.error && <ErrorState message={jobs.error} onRetry={jobs.refresh} />}
    {resource.error && <ErrorState message={resource.error} onRetry={refresh} />}
    {error && <ErrorState message={error} />}
    {catalog.loading && !catalog.data && <Skeleton lines={2} />}
    {!!catalog.data?.warnings.length && <details><summary>{t('Source processing limitations', '원문 처리 제한')}</summary>
      <ul>{catalog.data.warnings.map((code) => <li key={code}>{limitation(code, t)}</li>)}</ul>
    </details>}
    {catalog.data?.provider === 'offline' && <p className="knowledge-notice">{t('Offline mode shows sample explanations.', '오프라인 모드는 설명 예시를 표시합니다.')}</p>}
    {catalog.data?.provider === 'disabled' && <p className="knowledge-notice">{t('Configure an AI provider to generate explanations.', '설명을 생성하려면 AI 제공자를 설정하세요.')}</p>}
    {catalog.data?.provider !== 'disabled' && <label className="explanation-consent">
      <input type="checkbox" checked={consent} disabled={action === 'generate'} onChange={(event) => setConsent(event.target.checked)} />
      {' '}{t('Share these source pages with the selected AI provider', '선택한 AI 제공자에 원본 페이지 공유')}</label>}
    {!!units.length && catalog.data?.provider !== 'disabled' && <details open={!id ? true : undefined}>
      <summary>{t('Generate explanations', '설명 생성')}</summary>
      <form className="editor-form explanation-form" onSubmit={(event) => void submit(event)}>
        <div className="plan-fields">
          <label>{t('Explanation language', '설명 언어')}<select className="field" name="language" defaultValue={output}>
            <option value="en">English</option><option value="ko">한국어</option>
          </select></label>
          <label>{t('Explanation detail', '설명 수준')}<select className="field" name="detail" defaultValue="standard">
            <option value="brief">{t('Brief', '간단히')}</option><option value="standard">{t('Standard', '표준')}</option>
            <option value="deep">{t('In depth', '자세히')}</option>
          </select></label>
        </div>
        <fieldset className="learning-checkboxes">
          <legend>{t('Source units', '설명할 범위')}</legend>
          <label><input type="checkbox" checked={selection === null} onChange={(event) => setSelection(event.target.checked ? null : [])} />
            {' '}{t('Every listed page or section', '목록의 모든 페이지 또는 섹션')}</label>
          {selection !== null && units.map((item) => <label key={item.ordinal}>
            <input type="checkbox" checked={selection.includes(item.ordinal)} onChange={(event) => setSelection(event.target.checked ?
              [...selection, item.ordinal] : selection.filter((number) => number !== item.ordinal))} />
            {' '}{sourceLabel(item.locator, t)}{item.has_text ? '' : t(' · No extracted text', ' · 추출된 텍스트 없음')}
          </label>)}
        </fieldset>
        {isPdf && <label><input type="checkbox" name="vision" /> {t('Include PDF page images for scans and diagrams', '스캔 및 도표를 위한 PDF 페이지 이미지 포함')}</label>}
        <Button type="submit" disabled={!consent || !!action || pending || selection?.length === 0}><Sparkles size={15} aria-hidden /> {t('Start explanation job', '설명 생성 시작')}</Button>
      </form>
    </details>}
    {!!jobs.data?.length && <label className="explanation-select">{t('Saved explanations', '저장된 설명')}
      <select className="field" value={id ?? ''} onChange={(event) => { setActive(event.target.value); setSelectedUnit(undefined); }}>
        {id && !jobs.data.some((job) => job.id === id) && <option value={id}>{t('New job', '새 작업')}</option>}
        {jobs.data.map((job) => <option key={job.id} value={job.id}>
          {formatDate(job.created_at)} · {job.options.language.toUpperCase()} · {job.options.units?.join(', ') || t('All units', '전체 범위')}
        </option>)}
      </select>
    </label>}
    {id && resource.loading && !batch && <Skeleton lines={2} />}
    {batch && unit && <>
      <div className="document-toolbar">
        <span aria-live="polite">{finished} / {batch.units.length} {t('explained', '설명 완료')}
          {' · '}{unavailable} {t('unavailable', '원문 없음')} · {failed} {t('failed or canceled', '실패 또는 취소')}</span>
        {pending && batch.status === 'active' && action === 'generate' && <Button size="small" variant="secondary"
          onClick={() => void change('pause')}>{t('Pause', '일시 정지')}</Button>}
        {pending && (batch.status === 'paused' || !action) && <Button size="small" variant="secondary" disabled={!consent || !!action}
          onClick={() => void change('resume')}>{t('Resume', '계속')}</Button>}
        {pending && <Button size="small" variant="secondary" disabled={!!action && action !== 'generate'}
          onClick={() => void change('cancel')}>{t('Cancel generation', '생성 취소')}</Button>}
        {isPdf && finished > 0 && <Button size="small" variant="secondary" disabled={!!action || pending}
          onClick={() => void exportPdf()}><Download size={15} aria-hidden /> {t('Export combined PDF', '통합 PDF 내보내기')}</Button>}
      </div>
      {!sameRevision && catalog.data && <p className="knowledge-notice">{t('These explanations use an older extraction revision.', '이 설명은 이전 추출 버전을 사용합니다.')}</p>}
      <div className="explanation-navigation">
        <label>{t('Go to page or section', '페이지 또는 섹션으로 이동')}<select className="field" value={unit.ordinal}
          onChange={(event) => setSelectedUnit(Number(event.target.value))}>
          {batch.units.map((item) => <option key={item.ordinal} value={item.ordinal}>{sourceLabel(item.locator, t)}</option>)}
        </select></label>
        {sameRevision && !pending && <Button size="small" variant="secondary" disabled={!consent || !!action}
          onClick={() => void start({ ...batch.options, units: [unit.ordinal], force: true })}>{t('Regenerate this unit', '이 부분 다시 생성')}</Button>}
      </div>
      {isPdf && <div className="document-toolbar" aria-label={t('Explanation views', '설명 보기')}>
        <Button size="small" variant="ghost" aria-pressed={view === 'explanation'} onClick={() => setView('explanation')}>{t('Explanations only', '설명만 보기')}</Button>
        <Button size="small" variant="ghost" aria-pressed={view === 'combined'} onClick={() => setView('combined')}>{t('Combined', '함께 보기')}</Button>
        <Button size="small" variant="ghost" aria-pressed={view === 'split'} onClick={() => setView('split')}>{t('Side by side', '나란히 보기')}</Button>
      </div>}
      <div className={isPdf && view === 'split' ? 'explanation-split' : 'explanation-combined'}>
        {isPdf && view !== 'explanation' && unit.locator.kind === 'page' && original(unit.locator.start)}
        <ExplanationContent unit={unit} />
      </div>
    </>}
  </section>;
}

function ExplanationContent({ unit }: { unit: ExplanationUnit }) {
  const { t } = useLocale();
  return <article className="explanation-content">
    <h3>{sourceLabel(unit.locator, t)}</h3>
    {unit.truncated && <p className="knowledge-notice">{t('Some text exceeded this unit’s input limit.', '일부 텍스트가 입력 제한을 초과했습니다.')}</p>}
    {unit.result ? sections(unit.result, t).map(({ title, lines }) => <section key={title}>
      <h4>{title}</h4>
      {lines.map((line, index) => <p key={index}>{line}</p>)}
    </section>) : <p>{unitState(unit, t)}</p>}
  </article>;
}
