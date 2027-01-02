'use client';
import dynamic from 'next/dynamic';

import { useEffect, useRef, useState } from 'react';
import type { JSONContent } from '@tiptap/react';
import { Sparkles } from 'lucide-react';
import { api, errorText, formatDate, type Material } from '@/lib/api';
import { issueText, type KnowledgeConfig } from '@/lib/knowledge';
import { jobProblem, jobLabel, questionLabel, questionLabels, type GenerateFrom, type Job, type Note, type NoteSummary, type QuestionKind, type Topic } from '@/lib/learning';
import { useResource } from '@/lib/use-resource';
import { useLocale } from '@/lib/locale';
import { Dialog } from '../dialog';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Citations, LearningError } from './shared';

const RichEditor = dynamic(() => import('./rich-editor').then((module) => module.RichEditor));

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
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState('');
  const retry = useRef<{ signature: string; id: string } | undefined>(undefined);
  const config = useResource<KnowledgeConfig>(base.replace(/\/learning$/, '/knowledge/config'));
  const ready = files.filter((file) => file.status === 'uploaded' && file.processing?.has_preview);
  const kind = from.kind;
  return <Dialog title={t(labels[kind], { notes: '노트 생성', quiz: '퀴즈 생성', cards: '플래시카드 생성', topics: '주제 추출' }[kind])} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const body = {
        kind, consent, provider: config.data?.provider, model: config.data?.model, source_ids: sources, topic_ids: selectedTopics.filter((id) =>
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
      {config.data && !config.data.can_tutor && <p className="knowledge-muted">{t('Connect an AI provider in Settings to generate study content.', '학습 자료를 생성하려면 설정에서 AI 제공자를 연결하세요.')}</p>}
      {ready.length === 0 && <p className="knowledge-muted">{t('Process a course material before generating study content.', '학습 자료를 생성하기 전에 원본 파일을 처리하세요.')}</p>}
      <fieldset className="learning-fieldset">
        <legend>{t('Sources', '참고 자료')}</legend>
        <label><input type="checkbox" checked={sources === null}
          onChange={(event) => setSources(event.currentTarget.checked ? null : [])} /> {selectedTopics.length ? t('Use the selected topics’ sources', '선택한 주제의 자료 사용') : t('Use all processed materials', '처리된 모든 자료 사용')}</label>
        {sources !== null && <div className="learning-checkboxes">{ready.map((file) => <label key={file.id}>
          <input type="checkbox" checked={sources.includes(file.id)} onChange={(event) => setSources(event.currentTarget.checked
            ? [...sources, file.id].slice(0, 24) : sources.filter((id) => id !== file.id))} /> {file.display_name}
        </label>)}</div>}
      </fieldset>
      {kind !== 'topics' && topics.length > 0 && <fieldset className="learning-fieldset">
        <legend>{t('Topics and learning objectives', '학습 주제와 목표')}</legend>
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
        <label htmlFor="generation-mode">{t('Study note format', '학습 노트 형식')}</label>
        <select id="generation-mode" name="mode" className="field">
          <option value="summary">{t('Concise summary', '간단한 요약')}</option><option value="lecture">{t('Detailed lecture notes', '상세 강의 노트')}</option>
          <option value="revision">{t('Exam revision notes', '시험 대비 노트')}</option><option value="concepts">{t('Key concepts and definitions', '핵심 개념과 정의')}</option>
          <option value="formulas">{t('Formulas and equations', '공식 및 수식')}</option>
        </select>
        <label htmlFor="generation-detail">{t('Detail', '자세한 정도')}</label>
        <select id="generation-detail" name="detail" className="field" defaultValue="standard">
          <option value="brief">{t('Brief', '간단히')}</option><option value="standard">{t('Standard', '표준')}</option><option value="extended">{t('Extended', '상세')}</option>
        </select>
      </>}
      {(kind === 'quiz' || kind === 'cards') && <>
        <label htmlFor="generation-count">{kind === 'quiz' ? t('Number of questions', '문항 수') : t('Number of cards', '카드 수')}</label>
        <Input id="generation-count" name="count" type="number" required min={5} max={20} defaultValue={5} />
      </>}
      {kind === 'quiz' && <>
        <label htmlFor="generation-difficulty">{t('Difficulty', '난이도')}</label>
        <select id="generation-difficulty" name="difficulty" className="field" defaultValue="intermediate">
          <option value="beginner">{t('Beginner', '초급')}</option><option value="intermediate">{t('Intermediate', '중급')}</option><option value="advanced">{t('Advanced', '고급')}</option>
        </select>
        <fieldset className="learning-fieldset"><legend>{t('Question types', '문항 유형')}</legend>
          <div className="learning-checkboxes">
            {questionTypes.map((type) => <label key={type}><input type="checkbox" checked={types.includes(type)}
              onChange={(event) => setTypes(event.currentTarget.checked ? questionTypes.filter((item) => item === type || types.includes(item))
                : types.filter((item) => item !== type))} /> {questionLabel(type, t)}</label>)}
          </div>
        </fieldset>
      </>}
      <label htmlFor="generation-instructions">{t('Instructions', '추가 요청')} <small>{t('optional', '선택 사항')}</small></label>
      <textarea id="generation-instructions" name="instructions" maxLength={1000} className="field field-textarea" />
      <LearningError message={error} />
      <label><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> {' '}
        {t('Share study material with the selected AI provider', '선택한 AI 제공자에 학습 자료 공유')}{config.data?.model ? ` · ${config.data.model}` : ''}</label>
      <div className="dialog-actions"><Button type="submit" disabled={busy || !consent || !config.data?.can_tutor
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
  const { t } = useLocale();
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
    if (kind === 'retry' && !window.confirm(t('Share the source material again to retry this request?', '이 요청을 다시 시도하기 위해 자료를 다시 공유할까요?'))) return;
    setBusy(job.id);
    setError('');
    try {
      const path = kind === 'topics' ? `${base}/topics/from-job/${job.id}`
        : `${base}/jobs/${job.id}${kind === 'retry' ? '/retry' : ''}`;
      await api(path, { method: kind === 'cancel' ? 'DELETE' : 'POST',
        body: kind === 'retry' ? { request_id: crypto.randomUUID(), consent: true } : undefined });
      if (kind === 'topics') onTopics();
      refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(''); }
  }

  return <div className="learning-jobs">
    <Button variant="ghost" size="small" aria-controls="learning-job-list" aria-expanded={expanded} onClick={() => {
      setOpen(!expanded); setOpenedFocus(focus); if (!expanded) refresh();
    }}><Sparkles size={16} aria-hidden /> {t('AI activity', 'AI 작업')}{pending ? t(' · working', ' · 처리 중') : ''}</Button>
    {expanded && <section id="learning-job-list" aria-label={t('Learning jobs', '학습 작업')} className="learning-panel">
      <LearningError message={error || jobs.error} />
      {jobs.loading && !jobs.data && <p role="status">{t('Loading AI activity…', 'AI 작업을 불러오는 중…')}</p>}
      {jobs.data?.length === 0 && <p className="knowledge-muted">{t('Generation and grading requests will appear here.', '생성 및 채점 요청이 여기에 표시됩니다.')}</p>}
      <ul className="learning-list">
        {jobs.data?.map((job) => <li key={job.id} className="learning-row">
          <div><strong>{jobLabel(job.kind, t)}</strong>
            <p className="knowledge-muted">{formatDate(job.created_at)} · {t(job.status === 'pending' ? 'Working…' : job.status, { pending: '처리 중…', complete: '완료', canceled: '취소됨', failed: '실패' }[job.status])}</p>
            {job.error_code && <p className="danger-text">{job.kind === 'grade' && job.error_code === 'provider_rejected_request'
              ? issueText(job.error_code) : jobProblem(job.error_code)}</p>}
          </div>
          <div className="learning-actions">
            {job.status === 'pending' && <Button variant="secondary" size="small" disabled={!!busy}
              onClick={() => void action(job, 'cancel')}>{t(`Cancel ${jobLabel(job.kind, t).toLowerCase()}`, `${jobLabel(job.kind, t)} 취소`)}</Button>}
            {(job.status === 'failed' || job.status === 'canceled' || job.error_code === 'sources_changed') && job.kind !== 'grade' &&
              <Button variant="secondary" size="small" disabled={!!busy} onClick={() => void action(job, 'retry')}>{t('Retry generation', '생성 재시도')}</Button>}
            {job.status === 'complete' && job.result?.draft && <Button size="small" onClick={() => setDraft(job)}>{t('Open draft', '초안 열기')}</Button>}
            {job.status === 'complete' && job.result?.draft && <Button size="small" variant="ghost" disabled={!!busy}
              onClick={() => void action(job, 'cancel')}>{t('Reject draft', '초안 폐기')}</Button>}
            {job.status === 'complete' && job.result?.artifact_id && (job.kind === 'quiz' || job.kind === 'cards') &&
              <Button size="small" onClick={() => onArtifact(job.kind as 'quiz' | 'cards', job.result!.artifact_id!)}>
                {job.kind === 'quiz' ? t('Open quiz', '퀴즈 열기') : t('Open deck', '덱 열기')}</Button>}
            {job.status === 'complete' && job.result?.topics && <Button size="small" disabled={!!busy ||
              job.result.topics.some((topic) => topic.citations.some((ref) => !ref.available))}
              onClick={() => void action(job, 'topics')}>{t('Accept topics', '주제 추가')}</Button>}
          </div>
          {job.result?.topics && <details className="job-proposals"><summary>{t('Proposed topics', '제안된 주제')}</summary>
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
  const { t } = useLocale();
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
      <label htmlFor="draft-title">{t('Draft title', '초안 제목')}</label>
      <Input id="draft-title" required maxLength={120} value={title} onChange={(event) => setTitle(event.currentTarget.value)} />
      <RichEditor initial={draft.document} label={t('Draft content', '초안 내용')} onChange={setDocument} />
      <Citations courseId={courseId} citations={draft.citations} />
      <label htmlFor="draft-target">{t('Save destination', '저장 위치')}</label>
      <select id="draft-target" className="field" value={target} onChange={(event) => setTarget(event.currentTarget.value)}>
        <option value="">{t('New note', '새 노트')}</option>{notes.data?.map((note) => <option key={note.id} value={note.id}>{note.title}</option>)}
      </select>
      <LearningError message={error || notes.error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{busy ? t('Saving…', '저장 중…') : target ? t('Append to note', '노트에 추가') : t('Save draft as note', '초안을 노트로 저장')}</Button></div>
    </form>
  </Dialog>;
}
