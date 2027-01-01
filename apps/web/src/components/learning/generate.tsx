'use client';

import { useEffect, useRef, useState } from 'react';
import type { JSONContent } from '@tiptap/react';
import { Sparkles } from 'lucide-react';
import { api, errorText, formatDate, type Material } from '@/lib/api';
import { issueText, type KnowledgeConfig } from '@/lib/knowledge';
import { jobProblem, jobsLabels, questionLabels, type GenerateFrom, type Job, type Note, type NoteSummary, type QuestionKind, type Topic } from '@/lib/learning';
import { useResource } from '@/lib/use-resource';
import { useLocale } from '@/lib/locale';
import { Dialog } from '../dialog';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { RichEditor } from './rich-editor';
import { Citations, LearningError } from './shared';

const labels = { notes: 'Generate notes', quiz: 'Generate quiz', cards: 'Generate flashcards', topics: 'Extract topics' } as const;
const questionTypes = Object.keys(questionLabels) as QuestionKind[];

export function GenerateDialog({ base, files, topics, from, onClose, onJob }: {
  base: string; files: Material[]; topics: Topic[]; from: GenerateFrom; onClose: () => void; onJob: (job: Job) => void;
}) {
  const { output, t } = useLocale();
  const [sources, setSources] = useState<string[] | null>(from.source ? [from.source] : null);
  const [selectedTopics, setSelectedTopics] = useState<string[]>(from.topic ? [from.topic] : []);
  const [objectives, setObjectives] = useState<string[]>([]);
  const [types, setTypes] = useState<QuestionKind[]>(questionTypes);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const retry = useRef<{ signature: string; id: string } | undefined>(undefined);
  const config = useResource<KnowledgeConfig>(base.replace(/\/learning$/, '/knowledge/config'));
  const ready = files.filter((file) => file.status === 'uploaded' && file.processing?.has_preview);
  const kind = from.kind;
  return <Dialog title={labels[kind]} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const body = {
        kind, source_ids: sources, topic_ids: selectedTopics.filter((id) =>
          !topics.find((topic) => topic.id === id)?.objectives.some((objective) => objectives.includes(objective.id))),
        objective_ids: objectives,
        language: String(fields.get('language')), instructions: String(fields.get('instructions') ?? ''),
        ...(kind === 'notes' ? { mode: String(fields.get('mode')), detail: String(fields.get('detail')) } : {}),
        ...(kind === 'quiz' ? { question_types: types, difficulty: String(fields.get('difficulty')) } : {}),
        ...(['quiz', 'cards'].includes(kind) ? { count: Number(fields.get('count')) } : {}),
      };
      const signature = JSON.stringify(body);
      if (retry.current?.signature !== signature) retry.current = { signature, id: crypto.randomUUID() };
      setBusy(true);
      setError('');
      try {
        const job = await api<Job>(`${base}/jobs`, { method: 'POST', body: { ...body, request_id: retry.current.id } });
        onJob(job);
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      {config.error && <LearningError message={config.error} />}
      {config.data && !config.data.can_tutor && <p className="knowledge-muted">{config.data.provider === 'openai'
        ? 'Enable external AI for this course in AI Tutor to generate study content.'
        : 'Course AI is unavailable in this workspace.'}</p>}
      {ready.length === 0 && <p className="knowledge-muted">Process a course material before generating study content.</p>}
      <fieldset className="learning-fieldset">
        <legend>Sources</legend>
        <label><input type="checkbox" checked={sources === null}
          onChange={(event) => setSources(event.currentTarget.checked ? null : [])} /> {selectedTopics.length ? 'Use the selected topics’ sources' : 'Use all processed materials'}</label>
        {sources !== null && <div className="learning-checkboxes">{ready.map((file) => <label key={file.id}>
          <input type="checkbox" checked={sources.includes(file.id)} onChange={(event) => setSources(event.currentTarget.checked
            ? [...sources, file.id].slice(0, 24) : sources.filter((id) => id !== file.id))} /> {file.display_name}
        </label>)}</div>}
      </fieldset>
      {kind !== 'topics' && topics.length > 0 && <fieldset className="learning-fieldset">
        <legend>Topics and learning objectives</legend>
        <div className="learning-checkboxes">{topics.map((topic) => <div key={topic.id}>
          <label><input type="checkbox" checked={selectedTopics.includes(topic.id)}
            onChange={(event) => {
              if (event.currentTarget.checked) setSelectedTopics([...selectedTopics, topic.id].slice(0, 12));
              else {
                setSelectedTopics(selectedTopics.filter((item) => item !== topic.id));
                setObjectives(objectives.filter((id) => !topic.objectives.some((objective) => objective.id === id)));
              }
            }} /> {topic.name}</label>
          {selectedTopics.includes(topic.id) && topic.objectives.length > 0 && <div className="generation-objectives">
            {topic.objectives.map((objective) => <label key={objective.id}>
              <input type="checkbox" checked={objectives.includes(objective.id)}
                onChange={(event) => setObjectives(event.currentTarget.checked ? [...objectives, objective.id].slice(0, 16)
                  : objectives.filter((id) => id !== objective.id))} /> {objective.description}
            </label>)}
          </div>}
        </div>)}</div>
      </fieldset>}
      <label htmlFor="generation-language">{t('Output language', '생성 언어')}</label>
      <Input id="generation-language" name="language" required defaultValue={output === 'ko' ? 'Korean' : 'English'} maxLength={40} />
      {kind === 'notes' && <>
        <label htmlFor="generation-mode">Study note format</label>
        <select id="generation-mode" name="mode" className="field">
          <option value="summary">Concise summary</option><option value="lecture">Detailed lecture notes</option>
          <option value="revision">Exam revision notes</option><option value="concepts">Key concepts and definitions</option>
          <option value="formulas">Formulas and equations</option>
        </select>
        <label htmlFor="generation-detail">Detail</label>
        <select id="generation-detail" name="detail" className="field" defaultValue="standard">
          <option value="brief">Brief</option><option value="standard">Standard</option><option value="extended">Extended</option>
        </select>
      </>}
      {(kind === 'quiz' || kind === 'cards') && <>
        <label htmlFor="generation-count">{kind === 'quiz' ? 'Number of questions' : 'Number of cards'}</label>
        <Input id="generation-count" name="count" type="number" required min={5} max={20} defaultValue={5} />
      </>}
      {kind === 'quiz' && <>
        <label htmlFor="generation-difficulty">Difficulty</label>
        <select id="generation-difficulty" name="difficulty" className="field" defaultValue="intermediate">
          <option value="beginner">Beginner</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option>
        </select>
        <fieldset className="learning-fieldset"><legend>Question types</legend>
          <div className="learning-checkboxes">
            {questionTypes.map((type) => <label key={type}><input type="checkbox" checked={types.includes(type)}
              onChange={(event) => setTypes(event.currentTarget.checked ? questionTypes.filter((item) => item === type || types.includes(item))
                : types.filter((item) => item !== type))} /> {questionLabels[type]}</label>)}
          </div>
        </fieldset>
      </>}
      <label htmlFor="generation-instructions">Instructions <small>optional</small></label>
      <textarea id="generation-instructions" name="instructions" maxLength={1000} className="field field-textarea" />
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy || !config.data?.can_tutor
        || ready.length === 0 || sources?.length === 0 || kind === 'quiz' && types.length === 0}>
        {busy ? 'Starting…' : labels[kind]}
      </Button></div>
    </form>
  </Dialog>;
}

export function LearningJobs({ base, courseId, stamp, focus, onArtifact, onNote, onTopics }: {
  base: string; courseId: string; stamp?: string; focus: number;
  onArtifact: (kind: 'quiz' | 'cards', id: string) => void; onNote: (id: string) => void; onTopics: () => void;
}) {
  const jobs = useResource<Job[]>(`${base}/jobs`);
  const refresh = jobs.refresh;
  const [open, setOpen] = useState(false);
  const [openedFocus, setOpenedFocus] = useState(focus);
  const [draft, setDraft] = useState<Job>();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const pending = jobs.data?.some((job) => job.status === 'pending');
  const expanded = open || openedFocus < focus;
  useEffect(() => { refresh(); }, [focus, stamp, refresh]);
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(refresh, 1600);
    return () => window.clearInterval(timer);
  }, [pending, refresh]);

  async function action(job: Job, kind: 'cancel' | 'retry' | 'topics') {
    setBusy(job.id);
    setError('');
    try {
      const path = kind === 'topics' ? `${base}/topics/from-job/${job.id}`
        : `${base}/jobs/${job.id}${kind === 'retry' ? '/retry' : ''}`;
      await api(path, { method: kind === 'cancel' ? 'DELETE' : 'POST',
        body: kind === 'retry' ? { request_id: crypto.randomUUID() } : undefined });
      if (kind === 'topics') onTopics();
      refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(''); }
  }

  return <div className="learning-jobs">
    <Button variant="ghost" size="small" aria-controls="learning-job-list" aria-expanded={expanded} onClick={() => {
      setOpen(!expanded); setOpenedFocus(focus); if (!expanded) refresh();
    }}><Sparkles size={16} aria-hidden /> AI activity{pending ? ' · working' : ''}</Button>
    {expanded && <section id="learning-job-list" aria-label="Learning jobs" className="learning-panel">
      <LearningError message={error || jobs.error} />
      {jobs.loading && !jobs.data && <p role="status">Loading AI activity…</p>}
      {jobs.data?.length === 0 && <p className="knowledge-muted">Generation and grading requests will appear here.</p>}
      <ul className="learning-list">
        {jobs.data?.map((job) => <li key={job.id} className="learning-row">
          <div><strong>{jobsLabels[job.kind]}</strong>
            <p className="knowledge-muted">{formatDate(job.created_at)} · {job.status === 'pending' ? 'Working…' : job.status}</p>
            {job.error_code && <p className="danger-text">{job.kind === 'grade' && job.error_code === 'provider_rejected_request'
              ? issueText(job.error_code) : jobProblem(job.error_code)}</p>}
          </div>
          <div className="learning-actions">
            {job.status === 'pending' && <Button variant="secondary" size="small" disabled={!!busy}
              onClick={() => void action(job, 'cancel')}>Cancel {jobsLabels[job.kind].toLowerCase()}</Button>}
            {(job.status === 'failed' || job.status === 'canceled' || job.error_code === 'sources_changed') && job.kind !== 'grade' &&
              <Button variant="secondary" size="small" disabled={!!busy} onClick={() => void action(job, 'retry')}>Retry generation</Button>}
            {job.status === 'complete' && job.result?.draft && <Button size="small" onClick={() => setDraft(job)}>Open draft</Button>}
            {job.status === 'complete' && job.result?.draft && <Button size="small" variant="ghost" disabled={!!busy}
              onClick={() => void action(job, 'cancel')}>Reject draft</Button>}
            {job.status === 'complete' && job.result?.artifact_id && (job.kind === 'quiz' || job.kind === 'cards') &&
              <Button size="small" onClick={() => onArtifact(job.kind as 'quiz' | 'cards', job.result!.artifact_id!)}>
                {job.kind === 'quiz' ? 'Open quiz' : 'Open deck'}</Button>}
            {job.status === 'complete' && job.result?.topics && <Button size="small" disabled={!!busy ||
              job.result.topics.some((topic) => topic.citations.some((ref) => !ref.available))}
              onClick={() => void action(job, 'topics')}>Accept topics</Button>}
          </div>
          {job.result?.topics && <details className="job-proposals"><summary>Proposed topics</summary>
            {job.result.topics.map((topic) => <div key={topic.name}><p><strong>{topic.name}</strong> · {topic.objectives.join(', ')}</p>
              <Citations courseId={courseId} citations={topic.citations} /></div>)}
          </details>}
        </li>)}
      </ul>
    </section>}
    {draft?.result?.draft && <DraftDialog base={base} courseId={courseId} job={draft} onClose={() => setDraft(undefined)}
      onSaved={(id) => { setDraft(undefined); setOpen(false); setOpenedFocus(focus); onNote(id); }} />}
  </div>;
}

function DraftDialog({ base, courseId, job, onSaved, onClose }: {
  base: string; courseId: string; job: Job; onSaved: (id: string) => void; onClose: () => void;
}) {
  const draft = job.result!.draft!;
  const [title, setTitle] = useState(draft.title);
  const [document, setDocument] = useState<JSONContent>(draft.document);
  const [target, setTarget] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const notes = useResource<NoteSummary[]>(`${base}/notes`);
  return <Dialog title="Edit study draft" description="Edit the draft, then save it as a new note or append it to an existing note."
    onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      setError('');
      setBusy(true);
      try {
        let note: Note;
        if (target) {
          const path = `${base}/notes/${target}`;
          const current = await api<Note>(path);
          note = await api<Note>(path, { method: 'PUT', body: {
            title: current.title, revision: current.revision, mutation_id: crypto.randomUUID(), draft_id: job.id,
            document: { type: 'doc', content: [...(current.document.content ?? []), ...(document.content ?? [])] },
          } });
        } else {
          note = await api<Note>(`${base}/notes`, { method: 'POST', body: { draft_id: job.id, title, document } });
        }
        onSaved(note.id);
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      <label htmlFor="draft-title">Draft title</label>
      <Input id="draft-title" required maxLength={120} value={title} onChange={(event) => setTitle(event.currentTarget.value)} />
      <RichEditor initial={draft.document} label="Draft content" onChange={setDocument} />
      <Citations courseId={courseId} citations={draft.citations} />
      <label htmlFor="draft-target">Save destination</label>
      <select id="draft-target" className="field" value={target} onChange={(event) => setTarget(event.currentTarget.value)}>
        <option value="">New note</option>{notes.data?.map((note) => <option key={note.id} value={note.id}>{note.title}</option>)}
      </select>
      <LearningError message={error || notes.error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{busy ? 'Saving…' : target ? 'Append to note' : 'Save draft as note'}</Button></div>
    </form>
  </Dialog>;
}
