'use client';

import dynamic from 'next/dynamic';
import { useLocale } from '@/lib/locale';

import { useCallback, useEffect, useRef, useState } from 'react';
import type { JSONContent } from '@tiptap/react';
import { BookOpen, Download, Paperclip, Plus, Search, Sparkles } from 'lucide-react';
import { api, ApiError, downloadFile, errorText, formatDate, type Material } from '@/lib/api';
import type { Note, NoteSummary } from '@/lib/learning';
import { downloadMarkdown } from '@/lib/note-markdown';
import { useResource } from '@/lib/use-resource';
import { DeleteModal } from '../course-modal';
import { EmptyState, ErrorState, Skeleton } from '../states';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Citations, LearningError } from './shared';

const RichEditor = dynamic(() => import('./rich-editor').then((module) => module.RichEditor), { loading: () => <Skeleton /> });

type Content = Pick<Note, 'title' | 'document'>;
type Packet = Content & { revision: number; mutation_id: string };
type Journal = { revision: number; latest: Content; pending?: Packet; dirty: boolean };

function loadJournal(key: string, note: Note): Journal {
  try {
    const stored = sessionStorage.getItem(key);
    if (stored) return JSON.parse(stored) as Journal;
  } catch { /* The server copy still works when browser storage is disabled. */ }
  return { revision: note.revision, latest: { title: note.title, document: note.document }, dirty: false };
}

export function Notebook({ base, courseId, selected, files, onSelect, onGenerate }: {
  base: string; courseId: string; selected?: string; files: Material[]; onSelect: (id?: string) => void; onGenerate: () => void;
}) {
  const { t } = useLocale();
  const [term, setTerm] = useState('');
  const [filter, setFilter] = useState('');
  const [offset, setOffset] = useState(0);
  const notes = useResource<NoteSummary[]>(`${base}/notes?q=${encodeURIComponent(filter)}&offset=${offset}`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function create() {
    setBusy(true);
    setError('');
    try {
      const note = await api<Note>(`${base}/notes`, { method: 'POST', body: {} });
      notes.refresh();
      onSelect(note.id);
    } catch (error) { setError(errorText(error)); }
    finally { setBusy(false); }
  }

  return <section aria-labelledby="notebook-heading">
    <div className="learning-heading">
      <h2 id="notebook-heading">{t('Notebook', '노트')}</h2>
      <div className="learning-actions">
        <Button variant="secondary" onClick={onGenerate}><Sparkles size={16} aria-hidden /> {t('Generate notes', '노트 생성')}</Button>
        <Button disabled={busy} onClick={() => void create()}><Plus size={16} aria-hidden /> {t('New note', '새 노트')}</Button>
      </div>
    </div>
    <LearningError message={error} />
    <div className="notebook-layout">
      <aside className="note-shelf" aria-label={t('Course notes', '폴더 노트')}>
        <form className="note-search" onSubmit={(event) => { event.preventDefault(); setFilter(term.trim()); setOffset(0); }}>
          <Input aria-label={t('Search notes', '노트 검색')} type="search" maxLength={120} placeholder={t('Search notes', '노트 검색')} value={term}
            onChange={(event) => setTerm(event.currentTarget.value)} />
          <Button type="submit" size="icon" variant="secondary" aria-label={t('Find notes', '노트 찾기')}><Search size={17} aria-hidden /></Button>
        </form>
        {notes.error && <ErrorState message={notes.error} onRetry={notes.refresh} />}
        {!notes.data && notes.loading && <Skeleton />}
        {notes.data?.length === 0 && <p className="knowledge-muted">{filter ? t('No matching notes.', '일치하는 노트가 없습니다.') : t('Your notes will appear here.', '저장한 노트가 여기에 표시됩니다.')}</p>}
        <ul className="note-list">
          {notes.data?.map((note) => <li key={note.id}>
            <button type="button" aria-current={selected === note.id ? 'true' : undefined}
              onClick={() => onSelect(note.id)}><strong>{note.title}</strong><small>{formatDate(note.updated_at)}</small></button>
          </li>)}
        </ul>
        <div className="learning-actions">
          {offset > 0 && <Button size="small" variant="ghost" onClick={() => setOffset(offset - 100)}>{t('Previous notes', '이전 노트')}</Button>}
          {notes.data?.length === 100 && <Button size="small" variant="ghost" onClick={() => setOffset(offset + 100)}>{t('More notes', '노트 더 보기')}</Button>}
        </div>
      </aside>
      <div className="notebook-page">
        {selected ? <OpenNote key={selected} base={base} courseId={courseId} id={selected} files={files} onSelect={onSelect} onSaved={notes.refresh} />
          : <EmptyState icon={BookOpen} title={t('Open a note', '노트 열기')} description={t('Choose a note, start a blank page, or generate a draft from course materials.', '노트를 열거나 빈 노트를 만들거나 자료로 초안을 생성하세요.')} />}
      </div>
    </div>
  </section>;
}

function OpenNote({ base, courseId, id, files, onSelect, onSaved }: {
  base: string; courseId: string; id: string; files: Material[]; onSelect: (id?: string) => void; onSaved: () => void;
}) {
  const path = `${base}/notes/${id}`;
  const note = useResource<Note>(path);
  const [editorVersion, setEditorVersion] = useState(0);
  function reload() {
    note.refresh();
    setEditorVersion((version) => version + 1);
  }
  if (note.loading && !note.data) return <Skeleton />;
  if (note.error) return <ErrorState message={note.error} onRetry={note.refresh} />;
  if (!note.data || (note.loading && editorVersion > 0)) return <Skeleton />;
  return <SavedEditor key={editorVersion} initial={note.data} courseId={courseId} path={path} base={base} files={files} onReload={reload}
    onSelect={onSelect} onSaved={onSaved} />;
}

function SavedEditor({ initial, courseId, base, path, files, onSaved, onSelect, onReload }: {
  initial: Note; courseId: string; base: string; path: string; files: Material[]; onSaved: () => void;
  onSelect: (id?: string) => void; onReload: () => void;
}) {
  const { t } = useLocale();
  const key = `lockin-note-journal:${initial.id}`;
  const [recovered] = useState(() => loadJournal(key, initial));
  const journal = useRef(recovered);
  const [title, setTitle] = useState(recovered.latest.title);
  const [citations, setCitations] = useState(initial.citations);
  const [status, setStatus] = useState<'saved' | 'waiting' | 'saving' | 'failed' | 'conflict'>(recovered.dirty ? 'waiting' : 'saved');
  const [error, setError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [journalFailed, setJournalFailed] = useState(false);
  const live = useRef(false);
  const locked = useRef(false);
  const conflict = useRef(false);
  const timer = useRef<number | undefined>(undefined);

  const persist = useCallback((record: Journal) => {
    journal.current = record;
    try {
      if (record.dirty) sessionStorage.setItem(key, JSON.stringify(record));
      else sessionStorage.removeItem(key);
    } catch { if (live.current) setJournalFailed(true); }
  }, [key]);

  const flush = useCallback(async function save() {
    window.clearTimeout(timer.current);
    const old = journal.current;
    if (!old.dirty || locked.current || conflict.current || !live.current) return;
    if (!old.latest.title.trim()) {
      setError('Enter a note title to finish saving.');
      setStatus('failed');
      return;
    }
    const packet = old.pending ?? { ...old.latest, title: old.latest.title.trim(),
      revision: old.revision, mutation_id: crypto.randomUUID() };
    persist({ ...old, pending: packet });
    locked.current = true;
    setStatus('saving');
    setError('');
    try {
      const saved = await api<Note>(path, { method: 'PUT', body: packet, signal: AbortSignal.timeout(12_000) });
      const latest = journal.current.latest;
      const dirty = latest !== old.latest || JSON.stringify({ ...latest, title: latest.title.trim() })
        !== JSON.stringify({ title: packet.title, document: packet.document });
      if (live.current) {
        persist({ revision: saved.revision, latest, dirty });
        setCitations(saved.citations);
        setStatus(dirty ? 'waiting' : 'saved');
        onSaved();
        if (dirty) timer.current = window.setTimeout(() => void save(), 500);
      }
    } catch (cause) {
      if (live.current) {
        conflict.current = cause instanceof ApiError && cause.status === 409;
        // A validation rejection never committed, so the next edit can replace the rejected packet.
        if (cause instanceof ApiError && [413, 422].includes(cause.status)) {
          persist({ ...journal.current, pending: undefined });
        }
        setStatus(conflict.current ? 'conflict' : 'failed');
        setError(conflict.current ? 'This note changed in another tab. Your edits are still in this tab.' : errorText(cause));
      }
    } finally { locked.current = false; }
  }, [path, onSaved, persist]);

  useEffect(() => {
    live.current = true;
    timer.current = window.setTimeout(() => void flush(), 450);
    const online = () => void flush();
    window.addEventListener('online', online);
    return () => {
      live.current = false;
      window.removeEventListener('online', online);
      window.clearTimeout(timer.current);
    };
  }, [flush]);

  function edit(values: Partial<Content>) {
    const current = journal.current;
    persist({ ...current, latest: { ...current.latest, ...values }, dirty: true });
    if (!conflict.current) {
      setStatus('waiting');
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void flush(), 650);
    }
  }

  async function copy(recovery = false) {
    setBusy(true);
    setError('');
    try {
      const latest = journal.current.latest;
      const copyTitle = (latest.title.trim() || 'Untitled note').slice(0, 106) + (recovery ? ' (recovered)' : ' (copy)');
      const note = await api<Note>(`${base}/notes`, { method: 'POST', body: {
        ...latest, duplicate_id: initial.id, title: copyTitle,
      } });
      if (recovery) persist({ ...journal.current, dirty: false });
      onSaved();
      onSelect(note.id);
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }

  return <article className="note-editor-panel">
    <div className="note-editor-head">
      <Input aria-label={t('Note title', '노트 제목')} value={title} maxLength={120} onChange={(event) => {
        setTitle(event.currentTarget.value); edit({ title: event.currentTarget.value });
      }} />
      <div className="learning-actions">
        <span role="status" className="note-save-status">{{
          saved: t('Saved', '저장됨'), waiting: t('Unsaved changes', '저장되지 않은 변경 사항'), saving: t('Saving…', '저장 중…'), failed: t('Save failed', '저장 실패'), conflict: t('Editing conflict', '수정 충돌'),
        }[status]}</span>
        <Button size="small" variant="ghost" disabled={busy} onClick={() => void copy()}>{t('Duplicate', '복제')}</Button>
        <Button size="small" variant="ghost" onClick={() => downloadMarkdown({ ...journal.current.latest, citations })}>
          <Download size={15} aria-hidden /> Markdown
        </Button>
        <Button size="small" variant="ghost" className="danger-text" disabled={status !== 'saved' || busy}
          onClick={() => setDeleting(true)}>{t('Delete note', '노트 삭제')}</Button>
      </div>
    </div>
    <LearningError message={error} />
    {journalFailed && <p className="knowledge-muted">{t('This browser cannot keep a recovery draft across reloads.', '이 브라우저에는 복구용 초안을 저장할 수 없습니다.')}</p>}
    {status === 'failed' && <Button variant="secondary" size="small" onClick={() => void flush()}>{t('Retry save', '저장 재시도')}</Button>}
    {status === 'conflict' && <div className="learning-actions">
      <Button variant="secondary" size="small" disabled={busy} onClick={() => void copy(true)}>{t('Save my edits as a copy', '수정 내용을 복사본으로 저장')}</Button>
      <Button variant="ghost" size="small" disabled={busy} onClick={() => {
        if (window.confirm(t('Discard the edits in this tab and open the latest saved note?', '이 탭의 수정 내용을 삭제하고 최신 노트를 열까요?'))) {
          persist({ ...journal.current, dirty: false });
          onReload();
        }
      }}>{t('Discard local edits', '이 기기의 수정 내용 삭제')}</Button>
    </div>}
    <RichEditor initial={recovered.latest.document} onChange={(document: JSONContent) => edit({ document })} />
    <Citations courseId={courseId} citations={citations} title={t('Notebook citations', '노트의 참고 자료')} />
    <NoteAttachments path={path} files={files} courseId={courseId} />
    {deleting && <DeleteModal title={t('Delete note?', '노트를 삭제할까요?')} description={t('This permanently removes the note and its saved revisions.', '노트와 저장된 수정 기록을 영구 삭제합니다.')}
      onClose={() => setDeleting(false)} onSettled={onSaved} action={async () => {
        await api(`${path}?revision=${journal.current.revision}`, { method: 'DELETE' });
        persist({ ...journal.current, dirty: false });
        onSelect();
      }} />}
  </article>;
}

interface Attachment { id: string; display_name: string }

function NoteAttachments({ path, files, courseId }: { path: string; files: Material[]; courseId: string }) {
  const { t } = useLocale();
  const endpoint = `${path}/attachments`;
  const attached = useResource<Attachment[]>(endpoint);
  const [material, setMaterial] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const options = files.filter((file) => file.status === 'uploaded' && !attached.data?.some((item) => item.id === file.id));
  const available = new Set(files.filter((file) => file.status === 'uploaded').map((file) => file.id));

  async function change(id: string, remove = false) {
    setBusy(true);
    setError('');
    try {
      await api(`${endpoint}/${id}`, { method: remove ? 'DELETE' : 'PUT' });
      setMaterial('');
      attached.refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }

  return <details className="note-attachments">
    <summary><Paperclip size={16} aria-hidden /> {t('Attachments', '첨부 파일')}</summary>
    <LearningError message={error} />
    {attached.error && <ErrorState message={attached.error} onRetry={attached.refresh} />}
    <ul className="learning-list" aria-label={t('Note attachments', '노트 첨부 파일')}>
      {attached.data?.filter((item) => available.has(item.id)).map((item) => <li key={item.id} className="learning-row">
        <button className="text-link" type="button" onClick={() => void downloadFile(courseId, item.id, item.display_name)
          .catch((cause: unknown) => setError(errorText(cause)))}>{item.display_name}</button>
        <Button variant="ghost" size="small" disabled={busy} aria-label={`Detach ${item.display_name}`}
          onClick={() => void change(item.id, true)}>{t('Detach', '첨부 해제')}</Button>
      </li>)}
    </ul>
    {attached.data && options.length > 0 && <form className="learning-actions" onSubmit={(event) => {
      event.preventDefault();
      if (material) void change(material);
    }}>
      <select className="knowledge-select" aria-label={t('Course material to attach', '첨부할 학습 자료')} value={material}
        onChange={(event) => setMaterial(event.currentTarget.value)}>
        <option value="">{t('Choose a course material', '학습 자료 선택')}</option>
        {options.map((file) => <option key={file.id} value={file.id}>{file.display_name}</option>)}
      </select>
      <Button type="submit" size="small" variant="secondary" disabled={busy || !material}>{t('Attach material', '자료 첨부')}</Button>
    </form>}
    {attached.data && !options.length && !attached.data.length && <p className="knowledge-muted">{t('Upload a course material to attach it here.', '여기에 첨부할 자료를 먼저 업로드하세요.')}</p>}
  </details>;
}
