'use client';

import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from 'react';
import { ArrowLeft, BookOpen, Download, FileSearch, Plus, Search } from 'lucide-react';
import { api, downloadFile, errorText, type Material } from '@/lib/api';
import { issueText, locationText, type Conversation, type Evidence, type KnowledgeConfig, type Preview, type Turn } from '@/lib/knowledge';
import { useResource } from '@/lib/use-resource';
import { ErrorState } from './states';
import { Button } from './ui/button';
import { Input } from './ui/input';

export type OpenSource = { material: string } | { evidence: Evidence };
const EMPTY: Material[] = [];

export function KnowledgeWorkspace({ courseId, files = EMPTY, source, onSource, onSaveNote, pinned }: {
  courseId: string; files?: Material[]; source?: OpenSource; onSource: (source?: OpenSource) => void; onSaveNote: (turn: string) => Promise<void>;
  pinned?: string;
}) {
  const base = `/courses/${courseId}`;
  const config = useResource<KnowledgeConfig>(`${base}/knowledge/config`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [width, setWidth] = useState(44);
  const sourceTitle = useRef<HTMLHeadingElement>(null);
  const fingerprint = files.filter((file) => file.processing?.has_preview)
    .map((file) => `${file.id}:${file.processing?.updated_at}`).join('|');

  useEffect(() => {
    if (source) sourceTitle.current?.focus({ preventScroll: true });
  }, [source]);

  async function consent(allow: boolean) {
    setError('');
    setBusy(true);
    try {
      await api(`${base}/knowledge/config`, { method: 'PUT', body: { allow_openai: allow } });
      config.refresh();
    } catch (error) {
      setError(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  return <section className="materials-section knowledge-workspace" aria-labelledby="knowledge-heading">
    <div className="section-title"><h2 id="knowledge-heading">Study workspace</h2></div>
    {config.error && <ErrorState message={config.error} status={config.status} onRetry={config.refresh} />}
    {error && <p role="alert" className="error-box">{error}</p>}
    {config.data?.provider === 'openai' && <div className="knowledge-notice">
      <label><input type="checkbox" checked={config.data.allow_openai} disabled={busy || config.loading}
        onChange={(event) => void consent(event.currentTarget.checked)} /> Allow OpenAI for this course</label>
      <p>When enabled, indexing sends extracted text to OpenAI. The tutor sends questions, recent questions, and selected excerpts. Learning generation sends selected excerpts and your options. Rubric grading also sends submitted written answers. Reprocess files to build an AI index after enabling.</p>
      {config.data.allow_openai && !config.data.can_tutor && <p>Server-side OpenAI credentials are missing. Text search remains available.</p>}
    </div>}
    {config.data?.provider === 'disabled' && <p className="knowledge-notice">AI Tutor is unavailable. Extracted content can be previewed and searched locally.</p>}
    {config.data?.provider === 'offline' && <p className="knowledge-notice">Offline demo mode uses deterministic text excerpts. Course content stays local.</p>}
    <label className="knowledge-resize">Source panel width
      <input aria-label="Source panel width" type="range" min={32} max={62} value={width}
        onChange={(event) => setWidth(Number(event.currentTarget.value))} />
    </label>
    <div className="knowledge-columns" style={{ '--source-width': `${width}fr`, '--tutor-width': `${100 - width}fr` } as CSSProperties}>
      <section className="knowledge-panel" aria-labelledby="sources-heading">
        <h3 id="sources-heading" tabIndex={-1} ref={sourceTitle}><FileSearch size={18} aria-hidden /> Sources</h3>
        {source ? <SourceView key={'evidence' in source ? source.evidence.chunk_id : source.material}
          base={base} courseId={courseId} source={source} stamp={fingerprint} close={() => onSource()} />
          : <SourceSearch base={base} stamp={fingerprint} open={(evidence) => onSource({ evidence })} />}
      </section>
      <TutorPanel base={base} config={config.data} files={files} stamp={fingerprint} onSaveNote={onSaveNote} pinned={pinned}
        open={(evidence) => { onSource({ evidence }); sourceTitle.current?.scrollIntoView({ block: 'nearest' }); }} />
    </div>
  </section>;
}

function SourceSearch({ base, stamp, open }: { base: string; stamp: string; open: (row: Evidence) => void }) {
  const [query, setQuery] = useState('');
  const matches = useResource<Evidence[]>(`${base}/knowledge/search?q=${encodeURIComponent(query)}`);
  const refresh = matches.refresh;
  useEffect(() => { refresh(); }, [stamp, refresh]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const q = String(new FormData(event.currentTarget).get('source-query') ?? '').trim();
    if (q === query) refresh();
    else setQuery(q);
  }

  return <>
    <form className="knowledge-search" onSubmit={search}>
      <label className="sr-only" htmlFor="source-query">Search course sources</label>
      <Input name="source-query" id="source-query" placeholder="Search extracted text" maxLength={180} />
      <Button type="submit" variant="secondary" aria-label="Search sources"><Search size={17} aria-hidden /></Button>
    </form>
    {matches.error && <ErrorState message={matches.error} status={matches.status} onRetry={refresh} />}
    {matches.loading && !matches.data && <p className="knowledge-muted" role="status">Loading sources…</p>}
    {matches.data?.length === 0 && <p className="knowledge-muted">{query ? 'No matching excerpts.' : 'Extracted materials will appear here.'}</p>}
    <div className="source-results" aria-label="Search results">
      {matches.data?.map((item) => <EvidenceCard key={item.chunk_id} item={item} open={() => open(item)} />)}
    </div>
  </>;
}

function EvidenceCard({ item, open }: { item: Evidence; open: () => void }) {
  return <button type="button" className="evidence-card" onClick={open}>
    <strong>{item.ordinal !== null ? `[${item.ordinal + 1}] ` : ''}{item.filename}</strong>
    <span>{locationText(item.locator)}</span>
    <span className="evidence-excerpt">{item.excerpt}</span>
  </button>;
}

function SourceView({ base, source, stamp, courseId, close }: {
  base: string; source: OpenSource; stamp: string; courseId: string; close: () => void;
}) {
  const citation = 'evidence' in source ? source.evidence : undefined;
  const material = 'material' in source ? source.material : source.evidence.material_id;
  const [offset, setOffset] = useState(0);
  const [previewMode, setPreviewMode] = useState(!citation);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState('');
  const content = useResource<Evidence | Preview>(previewMode
    ? `${base}/files/${material}/preview?offset=${offset}` : `${base}/knowledge/evidence/${citation!.chunk_id}`);
  const refresh = content.refresh;
  useEffect(() => { refresh(); }, [stamp, refresh]);
  const data = content.data;

  async function download() {
    setError('');
    setDownloading(true);
    try { await downloadFile(courseId, material); }
    catch (error) { setError(errorText(error)); }
    finally { setDownloading(false); }
  }

  return <div className="source-view">
    <Button variant="ghost" size="small" onClick={close}><ArrowLeft size={16} aria-hidden /> Back to search</Button>
    {content.error && <ErrorState message={content.error} status={content.status} onRetry={content.refresh} />}
    {content.loading && !data && <p role="status">Opening source…</p>}
    {data && !content.error && <>
      <strong className="source-filename">{data.filename}</strong>
      <Button variant="secondary" size="small" disabled={downloading} onClick={() => void download()}><Download size={16} aria-hidden /> Download original</Button>
      {error && <p role="alert" className="error-box">{error}</p>}
      {'blocks' in data ? <>
        {data.warnings.length > 0 && <ul className="knowledge-warnings">{data.warnings.map((warning) => <li key={warning}>{issueText(warning)}</li>)}</ul>}
        <div className="document-preview" aria-label="Extracted content">
          {data.blocks.map((block, index) => <div key={index} className={`document-block document-${block.kind}`}>
            <small>{locationText(block.locator)}</small>
            {block.kind === 'heading' ? <h4>{block.text}</h4> : <p>{block.text}</p>}
          </div>)}
        </div>
        <div className="knowledge-controls">
          {offset > 0 && <Button variant="secondary" size="small" onClick={() => setOffset(Math.max(0, offset - 24))}>Previous blocks</Button>}
          {data.next_offset !== null && <Button variant="secondary" size="small" onClick={() => setOffset(data.next_offset!)}>Next blocks</Button>}
        </div>
      </> : <>
        <div className="document-block"><small>{locationText(data.locator)}</small>
          <blockquote aria-label="Supporting text">{citation?.revision_id === data.revision_id ? citation.excerpt : data.excerpt}</blockquote>
        </div>
        <Button variant="secondary" size="small" onClick={() => setPreviewMode(true)}><BookOpen size={16} aria-hidden /> Read extracted document</Button>
      </>}
    </>}
  </div>;
}

function TutorPanel({ base, config, files, stamp, open, onSaveNote, pinned }: {
  base: string; config?: KnowledgeConfig; files: Material[]; stamp: string; open: (row: Evidence) => void; onSaveNote: (turn: string) => Promise<void>;
  pinned?: string;
}) {
  const conversations = useResource<Conversation[]>(`${base}/tutor/conversations`);
  const [chosen, setChosen] = useState('');
  const [created, setCreated] = useState<Conversation>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const available = conversations.data?.filter((item) => !pinned ||
    (item.source_ids?.length === 1 && item.source_ids[0] === pinned));
  const active = available?.find((item) => item.id === chosen) ?? (created?.id === chosen ? created : undefined)
    ?? available?.[0];

  async function create() {
    setBusy(true);
    setError('');
    try {
      const thread = await api<Conversation>(`${base}/tutor/conversations`, { method: 'POST', body: pinned ? { source_ids: [pinned] } : {} });
      setCreated(thread);
      setChosen(thread.id);
      conversations.refresh();
    } catch (error) {
      setError(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  return <section className="knowledge-panel" aria-labelledby="tutor-heading">
    <h3 id="tutor-heading"><BookOpen size={18} aria-hidden /> AI Tutor</h3>
    <div className="knowledge-controls">
      {(available?.length || created) ? <>
        <label className="sr-only" htmlFor="tutor-thread">Conversation history</label>
        <select id="tutor-thread" className="knowledge-select" value={active?.id ?? ''}
          onChange={(event) => setChosen(event.currentTarget.value)}>
          {created && !available?.some(({ id }) => id === created.id) && <option value={created.id}>{created.title}</option>}
          {available?.map((item) => <option value={item.id} key={item.id}>{item.title}</option>)}
        </select>
      </> : null}
      <Button variant="secondary" size="small" onClick={() => void create()} disabled={busy || !config?.can_tutor}><Plus size={16} aria-hidden /> New conversation</Button>
    </div>
    {error && <p className="error-box" role="alert">{error}</p>}
    {conversations.error && <ErrorState message={conversations.error} onRetry={conversations.refresh} />}
    {active ? <Thread key={active.id} base={base} thread={active} files={files} stamp={stamp}
      enabled={Boolean(config?.can_tutor)} indexModel={config?.embedding_model} open={open} onSent={conversations.refresh} onSaveNote={onSaveNote} pinned={pinned} />
      : <p className="knowledge-muted">{config?.can_tutor ? 'Start a conversation to ask about your course sources.' : 'Enable a configured AI provider to ask questions.'}</p>}
  </section>;
}

function Thread({ base, thread, files, stamp, enabled, indexModel, open, onSent, onSaveNote, pinned }: {
  base: string; thread: Conversation; files: Material[]; stamp: string; enabled: boolean; indexModel?: string | null;
  open: (row: Evidence) => void; onSent: () => void; onSaveNote: (turn: string) => Promise<void>;
  pinned?: string;
}) {
  const path = `${base}/tutor/conversations/${thread.id}/turns`;
  const [savingNote, setSavingNote] = useState('');
  const [noteError, setNoteError] = useState('');
  const turns = useResource<Turn[]>(path);
  const [olderPage, setOlder] = useState<{ stamp: string; turns: Turn[] }>({ stamp, turns: [] });
  const older = olderPage.stamp === stamp ? olderPage.turns : [];
  const [selected, setSelected] = useState<string[] | null>(thread.source_ids);
  const [question, setQuestion] = useState('');
  const [mode, setMode] = useState<'explain' | 'guide'>('explain');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const request = useRef<{ id: string; signature: string } | undefined>(undefined);
  const eligible = files.filter(({ processing, status }) => status === 'uploaded' && processing?.indexed && processing.embedding_model === indexModel);
  const pending = turns.data?.find(({ status }) => status === 'pending');
  const refresh = turns.refresh;

  useEffect(() => { refresh(); }, [stamp, refresh]);
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(refresh, 1400);
    return () => window.clearInterval(timer);
  }, [pending, refresh]);

  async function send(text: string, style: Turn['mode'], sources: string[] | null) {
    setError('');
    if (!text.trim() || !enabled || busy || pending) return;
    const sourceIds = (pinned ? [pinned] : sources)?.filter((id) => eligible.some((file) => file.id === id)) ?? null;
    if (sourceIds?.length === 0) { setError('Select at least one indexed file.'); return; }
    const signature = JSON.stringify([text, style, sourceIds]);
    if (request.current?.signature !== signature) request.current = { id: crypto.randomUUID(), signature };
    setBusy(true);
    try {
      await api<Turn>(path, { method: 'POST', body: { request_id: request.current.id, text, mode: style, source_ids: sourceIds } });
      request.current = undefined;
      setQuestion('');
      refresh();
      onSent();
    } catch (error) { setError(errorText(error)); refresh(); }
    finally { setBusy(false); }
  }

  async function cancel(id: string) {
    try { await api(`${path}/${id}`, { method: 'DELETE' }); refresh(); }
    catch (error) { setError(errorText(error)); }
  }

  async function olderTurns() {
    const first = older[0] ?? turns.data?.[0];
    if (!first) return;
    try {
      const results = await api<Turn[]>(`${path}?before=${encodeURIComponent(first.created_at)}`);
      setOlder({ stamp, turns: [...results, ...older] });
      if (!results.length) setError('You have reached the start of this conversation.');
    } catch (error) { setError(errorText(error)); }
  }

  const currentIds = new Set(turns.data?.map((turn) => turn.id));
  const olderVisible = older.filter((turn) => !currentIds.has(turn.id));
  return <>
    {turns.error && <ErrorState message={turns.error} onRetry={refresh} />}
    <div className="tutor-history" aria-label="Tutor messages" role="log" aria-live="polite">
      {(turns.data?.length === 40 || older.length > 0) && <Button variant="ghost" size="small" onClick={() => void olderTurns()}>Earlier messages</Button>}
      {[...olderVisible, ...(turns.data ?? [])].map((turn) => <article key={turn.id} className="tutor-turn">
        <p className="student-question">{turn.question}</p>
        {turn.status === 'pending' && <div className="knowledge-controls"><span role="status">Finding evidence…</span>
          <Button size="small" variant="secondary" onClick={() => void cancel(turn.id)}>Cancel answer</Button></div>}
        {turn.answer && <p className="tutor-answer">{turn.answer}</p>}
        {turn.status === 'source_removed' && <p className="knowledge-muted">Answer removed with its source material.</p>}
        {turn.sources_changed && <p className="knowledge-muted">Some cited excerpts are unavailable after reprocessing.</p>}
        {turn.status === 'canceled' && <p className="knowledge-muted">Answer canceled.</p>}
        {turn.status === 'failed' && <p className="error-box" role="alert">{issueText(turn.error_code ?? 'answer_failed')}</p>}
        {['failed', 'canceled'].includes(turn.status) && <Button size="small" variant="secondary" disabled={busy || !!pending || !enabled}
          onClick={() => void send(turn.question, turn.mode, turn.source_ids)}>Retry answer</Button>}
        {turn.citations.length > 0 && <div className="source-results" aria-label="Citations">
          {turn.citations.map((citation) => <EvidenceCard key={citation.ordinal ?? citation.chunk_id} item={citation} open={() => open(citation)} />)}
        </div>}
        {turn.status === 'complete' && turn.citations.length > 0 && !turn.sources_changed &&
          <Button size="small" variant="ghost" disabled={!!savingNote} onClick={async () => {
            setSavingNote(turn.id);
            setNoteError('');
            try { await onSaveNote(turn.id); }
            catch (cause) { setNoteError(errorText(cause)); }
            finally { setSavingNote(''); }
          }}>{savingNote === turn.id ? 'Saving note…' : 'Save to notebook'}</Button>}
      </article>)}
    </div>
    {noteError && <p role="alert" className="error-box">{noteError}</p>}
    {eligible.length === 0 && <p className="knowledge-muted">Add or reprocess course materials to make sources available to the tutor.</p>}
    <form className="tutor-form" onSubmit={(event) => { event.preventDefault(); void send(question, mode, selected); }}>
      {pinned ? <p className="knowledge-muted">Source: {files.find(({ id }) => id === pinned)?.display_name}</p> :
        <fieldset className="tutor-sources" disabled={!enabled || busy || !!pending || eligible.length === 0}>
        <legend>Question sources</legend>
        <label><input type="checkbox" checked={selected === null}
          onChange={(event) => setSelected(event.currentTarget.checked ? null : [])} /> All indexed materials</label>
        {selected !== null && <div className="source-options">
          {eligible.map((file) => <label key={file.id}><input type="checkbox" checked={selected.includes(file.id)}
            onChange={(event) => setSelected(event.currentTarget.checked ? [...selected, file.id].slice(0, 32) : selected.filter((id) => id !== file.id))} /> {file.display_name}</label>)}
        </div>}
      </fieldset>}
      <label htmlFor="tutor-question">Ask a question</label>
      <textarea id="tutor-question" value={question} maxLength={3000} required
        onChange={(event) => setQuestion(event.currentTarget.value)} placeholder="What would you like to understand?" />
      <div className="knowledge-controls">
        <label htmlFor="tutor-mode" className="sr-only">Tutor mode</label>
        <select id="tutor-mode" className="knowledge-select" value={mode} onChange={(event) => setMode(event.currentTarget.value as Turn['mode'])}>
          <option value="explain">Explain</option><option value="guide">Guide me</option>
        </select>
        <Button type="submit" disabled={!enabled || busy || !!pending || !question.trim() || eligible.length === 0}>{busy ? 'Sending…' : 'Ask tutor'}</Button>
      </div>
      {error && <p role="alert" className="error-box">{error}</p>}
    </form>
  </>;
}
