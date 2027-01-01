'use client';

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
import { RichEditor } from './rich-editor';
import { Citations, LearningError } from './shared';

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
      <h2 id="notebook-heading">Notebook</h2>
      <div className="learning-actions">
        <Button variant="secondary" onClick={onGenerate}><Sparkles size={16} aria-hidden /> Generate notes</Button>
        <Button disabled={busy} onClick={() => void create()}><Plus size={16} aria-hidden /> New note</Button>
      </div>
    </div>
    <LearningError message={error} />
    <div className="notebook-layout">
      <aside className="note-shelf" aria-label="Course notes">
        <form className="note-search" onSubmit={(event) => { event.preventDefault(); setFilter(term.trim()); setOffset(0); }}>
          <Input aria-label="Search notes" type="search" maxLength={120} placeholder="Search notes" value={term}
            onChange={(event) => setTerm(event.currentTarget.value)} />
          <Button type="submit" size="icon" variant="secondary" aria-label="Find notes"><Search size={17} aria-hidden /></Button>
        </form>
        {notes.error && <ErrorState message={notes.error} onRetry={notes.refresh} />}
        {!notes.data && notes.loading && <Skeleton />}
        {notes.data?.length === 0 && <p className="knowledge-muted">{filter ? 'No matching notes.' : 'Your notes will appear here.'}</p>}
        <ul className="note-list">
          {notes.data?.map((note) => <li key={note.id}>
            <button type="button" aria-current={selected === note.id ? 'true' : undefined}
              onClick={() => onSelect(note.id)}><strong>{note.title}</strong><small>{formatDate(note.updated_at)}</small></button>
          </li>)}
        </ul>
        <div className="learning-actions">
          {offset > 0 && <Button size="small" variant="ghost" onClick={() => setOffset(offset - 100)}>Previous notes</Button>}
          {notes.data?.length === 100 && <Button size="small" variant="ghost" onClick={() => setOffset(offset + 100)}>More notes</Button>}
        </div>
      </aside>
      <div className="notebook-page">
        {selected ? <OpenNote key={selected} base={base} courseId={courseId} id={selected} files={files} onSelect={onSelect} onSaved={notes.refresh} />
          : <EmptyState icon={BookOpen} title="Open a note" description="Choose a note, start a blank page, or generate a draft from course materials." />}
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
      <Input aria-label="Note title" value={title} maxLength={120} onChange={(event) => {
        setTitle(event.currentTarget.value); edit({ title: event.currentTarget.value });
      }} />
      <div className="learning-actions">
        <span role="status" className="note-save-status">{{
          saved: 'Saved', waiting: 'Unsaved changes', saving: 'Saving…', failed: 'Save failed', conflict: 'Editing conflict',
        }[status]}</span>
        <Button size="small" variant="ghost" disabled={busy} onClick={() => void copy()}>Duplicate</Button>
        <Button size="small" variant="ghost" onClick={() => downloadMarkdown({ ...journal.current.latest, citations })}>
          <Download size={15} aria-hidden /> Markdown
        </Button>
        <Button size="small" variant="ghost" className="danger-text" disabled={status !== 'saved' || busy}
          onClick={() => setDeleting(true)}>Delete note</Button>
      </div>
    </div>
    <LearningError message={error} />
    {journalFailed && <p className="knowledge-muted">This browser cannot keep a recovery draft across reloads.</p>}
    {status === 'failed' && <Button variant="secondary" size="small" onClick={() => void flush()}>Retry save</Button>}
    {status === 'conflict' && <div className="learning-actions">
      <Button variant="secondary" size="small" disabled={busy} onClick={() => void copy(true)}>Save my edits as a copy</Button>
      <Button variant="ghost" size="small" disabled={busy} onClick={() => {
        if (window.confirm('Discard the edits in this tab and open the latest saved note?')) {
          persist({ ...journal.current, dirty: false });
          onReload();
        }
      }}>Discard local edits</Button>
    </div>}
    <RichEditor initial={recovered.latest.document} onChange={(document: JSONContent) => edit({ document })} />
    <Citations courseId={courseId} citations={citations} title="Notebook citations" />
    <NoteAttachments path={path} files={files} courseId={courseId} />
    {deleting && <DeleteModal title="Delete note?" description="This permanently removes the note and its saved revisions."
      onClose={() => setDeleting(false)} onSettled={onSaved} action={async () => {
        await api(`${path}?revision=${journal.current.revision}`, { method: 'DELETE' });
        persist({ ...journal.current, dirty: false });
        onSelect();
      }} />}
  </article>;
}

interface Attachment { id: string; display_name: string }

function NoteAttachments({ path, files, courseId }: { path: string; files: Material[]; courseId: string }) {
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
    <summary><Paperclip size={16} aria-hidden /> Attachments</summary>
    <LearningError message={error} />
    {attached.error && <ErrorState message={attached.error} onRetry={attached.refresh} />}
    <ul className="learning-list" aria-label="Note attachments">
      {attached.data?.filter((item) => available.has(item.id)).map((item) => <li key={item.id} className="learning-row">
        <button className="text-link" type="button" onClick={() => void downloadFile(courseId, item.id)
          .catch((cause: unknown) => setError(errorText(cause)))}>{item.display_name}</button>
        <Button variant="ghost" size="small" disabled={busy} aria-label={`Detach ${item.display_name}`}
          onClick={() => void change(item.id, true)}>Detach</Button>
      </li>)}
    </ul>
    {attached.data && options.length > 0 && <form className="learning-actions" onSubmit={(event) => {
      event.preventDefault();
      if (material) void change(material);
    }}>
      <select className="knowledge-select" aria-label="Course material to attach" value={material}
        onChange={(event) => setMaterial(event.currentTarget.value)}>
        <option value="">Choose a course material</option>
        {options.map((file) => <option key={file.id} value={file.id}>{file.display_name}</option>)}
      </select>
      <Button type="submit" size="small" variant="secondary" disabled={busy || !material}>Attach material</Button>
    </form>}
    {attached.data && !options.length && !attached.data.length && <p className="knowledge-muted">Upload a course material to attach it here.</p>}
  </details>;
}
