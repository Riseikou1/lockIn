'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Layers, ListChecks, Sparkles } from 'lucide-react';
import { api, errorText, formatDate } from '@/lib/api';
import { jobProblem, questionLabels, type Attempt, type AttemptSummary, type Card, type Deck, type Question,
  type Quiz, type Rating, type Review, type ReviewSession, type Topic } from '@/lib/learning';
import { useResource } from '@/lib/use-resource';
import { DeleteModal } from '../course-modal';
import { Dialog } from '../dialog';
import { EmptyState, ErrorState, Skeleton } from '../states';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Citations, LearningError } from './shared';

export type PracticeItem = { kind: 'attempt' | 'deck'; id: string };

export function Practice({ base, courseId, topics, open, onOpen, onGenerate, initial = 'quiz', showMistakes = false }: {
  base: string; courseId: string; topics: Topic[]; open?: PracticeItem; onOpen: (item?: PracticeItem) => void;
  onGenerate: (kind: 'quiz' | 'cards') => void;
  initial?: 'quiz' | 'cards'; showMistakes?: boolean;
}) {
  const [section, setSection] = useState<'quiz' | 'cards'>(initial);
  const [newDeck, setNewDeck] = useState(false);
  const quizzes = useResource<Quiz[]>(`${base}/quizzes`);
  const attempts = useResource<AttemptSummary[]>(`${base}/attempts`);
  const decks = useResource<Deck[]>(`${base}/decks`);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const startId = useRef<{ quiz: string; id: string } | undefined>(undefined);

  async function start(quiz: string) {
    setBusy(quiz);
    setError('');
    if (startId.current?.quiz !== quiz) startId.current = { quiz, id: crypto.randomUUID() };
    try {
      const item = await api<AttemptSummary>(`${base}/quizzes/${quiz}/attempts`, {
        method: 'POST', body: { request_id: startId.current.id },
      });
      startId.current = undefined;
      attempts.refresh();
      onOpen({ kind: 'attempt', id: item.id });
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(''); }
  }

  const mode = open?.kind === 'deck' ? 'cards' : open?.kind === 'attempt' ? 'quiz' : section;
  function back() { setSection(mode); onOpen(); attempts.refresh(); decks.refresh(); quizzes.refresh(); }
  return <section aria-labelledby="practice-heading">
    <div className="learning-heading"><h2 id="practice-heading">Practice</h2>
      <div className="learning-actions">
        <Button variant="secondary" size="small" onClick={() => { onOpen(); setSection('quiz'); }} aria-pressed={mode === 'quiz'}>Quizzes</Button>
        <Button variant="secondary" size="small" onClick={() => { onOpen(); setSection('cards'); }} aria-pressed={mode === 'cards'}>Flashcards</Button>
      </div>
    </div>
    <LearningError message={error} />
    {open?.kind === 'attempt' && <QuizAttempt key={open.id} id={open.id} base={base} courseId={courseId}
      quizzes={quizzes.data ?? []} back={back} retake={start} starting={!!busy} showMistakes={showMistakes} />}
    {open?.kind === 'deck' && <DeckWorkspace key={open.id} base={base} courseId={courseId} id={open.id}
      deck={decks.data?.find((item) => item.id === open.id)} topics={topics} onUpdate={decks.refresh} back={back} />}
    {!open && mode === 'quiz' && <div className="learning-panel">
      <div className="learning-heading"><h3>Course quizzes</h3><Button onClick={() => onGenerate('quiz')}><Sparkles size={16} aria-hidden /> Generate quiz</Button></div>
      {quizzes.error && <ErrorState message={quizzes.error} onRetry={quizzes.refresh} />}
      {!quizzes.data && quizzes.loading && <Skeleton />}
      {quizzes.data?.length === 0 && <EmptyState icon={ListChecks} title="No quizzes yet" description="Generate a quiz from processed materials or a learning topic." />}
      <ul className="learning-list">
        {quizzes.data?.map((quiz) => {
          const history = attempts.data?.filter((attempt) => attempt.quiz_id === quiz.id) ?? [];
          const active = history.find((attempt) => attempt.status !== 'submitted');
          return <li key={quiz.id} className="learning-row">
            <div><h4>{quiz.title}</h4><p className="knowledge-muted">{formatDate(quiz.created_at)}</p></div>
            <Button size="small" variant="secondary" disabled={!!busy} onClick={() => {
              if (active) onOpen({ kind: 'attempt', id: active.id }); else void start(quiz.id);
            }}>{active ? 'Resume quiz' : history.length ? 'Retake quiz' : 'Start quiz'}</Button>
            {history.some((item) => item.status === 'submitted') && <details className="job-proposals"><summary>Previous attempts</summary>
              <ul className="learning-list">{history.filter((item) => item.status === 'submitted').map((item) => <li key={item.id}>
                <button type="button" className="text-link" onClick={() => onOpen({ kind: 'attempt', id: item.id })}>
                  {formatDate(item.submitted_at ?? item.created_at)} · {item.score == null ? 'Ungradable' : `${item.score}%`}
                </button>
              </li>)}</ul>
            </details>}
          </li>;
        })}
      </ul>
      <LearningError message={attempts.error} />
    </div>}
    {!open && mode === 'cards' && <div className="learning-panel">
      <div className="learning-heading"><h3>Flashcard decks</h3><div className="learning-actions">
        <Button variant="secondary" onClick={() => setNewDeck(true)}>New deck</Button>
        <Button onClick={() => onGenerate('cards')}><Sparkles size={16} aria-hidden /> Generate flashcards</Button>
      </div></div>
      {decks.error && <ErrorState message={decks.error} onRetry={decks.refresh} />}
      {!decks.data && decks.loading && <Skeleton />}
      {decks.data?.length === 0 && <EmptyState icon={Layers} title="No decks yet" description="Create a deck and add cards, or generate one from the course materials." />}
      <ul className="learning-list">{decks.data?.map((deck) => <li className="learning-row" key={deck.id}>
        <div><h4>{deck.title}</h4><p className="knowledge-muted">{topics.find((topic) => topic.id === deck.topic_id)?.name ?? 'Course deck'}</p></div>
        <Button size="small" variant="secondary" aria-label={`Open deck ${deck.title}`} onClick={() => onOpen({ kind: 'deck', id: deck.id })}>Open deck</Button>
      </li>)}</ul>
    </div>}
    {newDeck && <DeckForm base={base} topics={topics} close={() => setNewDeck(false)} saved={(deck) => {
      decks.refresh(); setNewDeck(false); onOpen({ kind: 'deck', id: deck.id });
    }} />}
  </section>;
}

function QuizAttempt({ id, base, courseId, quizzes, back, retake, starting, showMistakes }: {
  id: string; base: string; courseId: string; quizzes: Quiz[]; back: () => void; retake: (quiz: string) => Promise<void>;
  starting: boolean; showMistakes: boolean;
}) {
  const path = `${base}/attempts/${id}`;
  const resource = useResource<Attempt>(path);
  const refresh = resource.refresh;
  const data = resource.data;
  const [index, setIndex] = useState(0);
  const [onlyMistakes, setOnlyMistakes] = useState(showMistakes);
  const [cancelError, setCancelError] = useState('');
  const [canceling, setCanceling] = useState(false);
  useEffect(() => {
    if (data?.status !== 'grading') return;
    const timer = window.setInterval(refresh, 1400);
    return () => window.clearInterval(timer);
  }, [data?.status, refresh]);
  const question = data?.questions[index];
  return <div className="learning-panel">
    <button type="button" className="text-link" onClick={back}><ArrowLeft size={16} aria-hidden /> Back to quizzes</button>
    <h3 className="practice-title">{quizzes.find((quiz) => quiz.id === data?.quiz_id)?.title ?? 'Quiz attempt'}</h3>
    {resource.error && <ErrorState message={resource.error} onRetry={refresh} />}
    {!data && resource.loading && <Skeleton />}
    {data?.status === 'grading' && <div className="learning-actions">
      <p role="status">Checking written answers against the rubric…</p>
      {data.grading_job_id && <Button variant="secondary" size="small" disabled={canceling} onClick={async () => {
        setCanceling(true);
        setCancelError('');
        try { await api(`${base}/jobs/${data.grading_job_id}`, { method: 'DELETE' }); refresh(); }
        catch (cause) { setCancelError(errorText(cause)); }
        finally { setCanceling(false); }
      }}>Cancel grading</Button>}
      <LearningError message={cancelError} />
    </div>}
    {data?.status === 'in_progress' && !resource.loading && question && <>
      {data.grading_error && <LearningError message={jobProblem(data.grading_error)} />}
      <QuestionEditor key={question.id} path={path} attempt={data} question={question} index={index}
        onPosition={(position) => { setIndex(position); refresh(); }} onRefresh={refresh} />
    </>}
    {data?.status === 'submitted' && <>
      <div className="score-strip"><div><strong>{data.score == null ? 'Ungradable' : `${data.score}%`}</strong>
        <span>{data.questions.filter((item) => item.grade && item.grade.awarded_points === item.grade.maximum_points
          && item.grade.maximum_points > 0).length} fully correct · {data.questions.length} questions</span>
      </div><Button variant="secondary" disabled={starting} onClick={() => void retake(data.quiz_id)}>Retake quiz</Button></div>
      <label className="learning-check"><input type="checkbox" checked={onlyMistakes} onChange={(event) => setOnlyMistakes(event.currentTarget.checked)} /> Show only mistakes and ungradable questions</label>
      <p className="knowledge-muted">Rubric grading is an estimate. Flag ambiguous questions during an attempt to exclude them from the score.</p>
      <ol className="quiz-results">
        {data.questions.map((item, position) => {
          const grade = item.grade;
          if (!grade || onlyMistakes && grade.maximum_points > 0 && grade.awarded_points === grade.maximum_points) return null;
          const label = !grade.maximum_points ? 'Ungradable'
            : grade.awarded_points === grade.maximum_points ? 'Correct'
              : grade.awarded_points ? 'Partial credit' : 'Incorrect';
          return <li key={item.id}><details>
            <summary><span>Question {position + 1} · {questionLabels[item.kind]}</span><strong>{label}</strong></summary>
            <p className="preserve-lines">{item.prompt}</p>
            <p><strong>Your answer</strong> {item.answer || 'Unanswered'}</p>
            {!!item.accepted?.length && <p><strong>Expected answer</strong> {item.accepted.join(' / ')}</p>}
            <p><strong>Explanation</strong> {grade.explanation}</p>
            {grade.maximum_points > 0 && <p className="knowledge-muted">{grade.awarded_points}/{grade.maximum_points} points · {grade.method === 'rubric' ? 'AI rubric' : 'Objective grading'}</p>}
            {!!grade.missing_concepts.length && <p><strong>Missing concepts</strong> {grade.missing_concepts.join(', ')}</p>}
            {!!grade.misconceptions.length && <p><strong>Misconceptions</strong> {grade.misconceptions.join(', ')}</p>}
            <Citations courseId={courseId} citations={item.citations ?? []} />
          </details></li>;
        })}
      </ol>
    </>}
  </div>;
}

function QuestionEditor({ path, attempt, question, index, onPosition, onRefresh }: {
  path: string; attempt: Attempt; question: Question; index: number; onPosition: (index: number) => void; onRefresh: () => void;
}) {
  const [input, setInput] = useState({ answer: question.answer, flagged: question.flagged });
  const [saved, setSaved] = useState(input);
  const [working, setWorking] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const rev = useRef(attempt.revision);
  const current = useRef(input);
  const previous = useRef(input);
  const pending = useRef<Promise<boolean> | undefined>(undefined);
  const requestId = useRef<string | undefined>(undefined);
  const save = useCallback(async function flush(): Promise<boolean> {
    if (pending.current) {
      const succeeded = await pending.current;
      return succeeded && flush();
    }
    const value = current.current;
    if (value === previous.current) return true;
    setSaving(true);
    setError('');
    const request = api<AttemptSummary>(`${path}/answers/${question.id}`, { method: 'PUT',
      body: { ...value, revision: rev.current }, signal: AbortSignal.timeout(12_000),
    }).then((next) => {
      rev.current = next.revision;
      previous.current = value;
      setSaved(value);
      return true;
    }).catch((cause: unknown) => { setError(errorText(cause)); return false; }).finally(() => {
      pending.current = undefined;
      setSaving(false);
    });
    pending.current = request;
    return request;
  }, [path, question.id]);

  useEffect(() => {
    if (input === saved) return;
    const timeout = window.setTimeout(() => void save(), 600);
    return () => window.clearTimeout(timeout);
  }, [input, saved, save]);

  function change(change: Partial<typeof input>) {
    current.current = { ...current.current, ...change };
    setInput(current.current);
  }

  async function move(position: number) {
    setWorking(true);
    if (await save()) onPosition(position);
    setWorking(false);
  }

  async function submit() {
    if (!window.confirm('Submit this attempt? You can review explanations after submission.')) return;
    setWorking(true);
    try {
      if (!await save()) return;
      requestId.current ??= crypto.randomUUID();
      const result = await api<AttemptSummary>(`${path}/submit`, { method: 'POST',
        body: { request_id: requestId.current, revision: rev.current } });
      if (result.status === 'in_progress') requestId.current = undefined;
      onRefresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setWorking(false); }
  }
  return <>
    <div className="quiz-position">
      <span>Question {index + 1} of {attempt.questions.length} · {questionLabels[question.kind]}</span>
      <div className="learning-actions" role="group" aria-label="Jump to question">
        {attempt.questions.map((entry, pos) => <Button key={entry.id} size="small" variant={pos === index ? 'primary' : 'secondary'}
          disabled={working} aria-label={`Question ${pos + 1}${entry.answer ? ', answered' : ''}`} aria-current={pos === index ? 'step' : undefined}
          onClick={() => void move(pos)}>{pos + 1}</Button>)}
      </div>
    </div>
    <fieldset disabled={working} className="quiz-question">
      <legend className="preserve-lines">{question.prompt}</legend>
      {question.options.length ? <div className="quiz-options">
        {question.options.map((option) => <label key={option}><input type="radio" name={question.id}
          checked={input.answer === option} onChange={() => change({ answer: option })} /> {option}</label>)}
      </div> : <textarea aria-label="Your answer" className="field field-textarea" maxLength={1500} value={input.answer}
        onChange={(event) => change({ answer: event.currentTarget.value })} />}
      <label className="learning-check"><input type="checkbox" checked={input.flagged}
        onChange={(event) => change({ flagged: event.currentTarget.checked })} /> Flag as ambiguous</label>
    </fieldset>
    <LearningError message={error} />
    <div className="learning-actions quiz-actions">
      <span role="status" className="knowledge-muted">{saving ? 'Saving answer…' : saved === input ? 'Progress saved' : 'Unsaved answer'}</span>
      {error && saved !== input && <Button variant="ghost" size="small" onClick={() => void save()}>Retry answer save</Button>}
      {index > 0 && <Button variant="secondary" disabled={working} onClick={() => void move(index - 1)}>Previous</Button>}
      {index + 1 < attempt.questions.length && <Button variant="secondary" disabled={working} onClick={() => void move(index + 1)}>Next question</Button>}
      <Button disabled={working || attempt.questions.every((item) => item.id === question.id
        ? !input.answer.trim() && !input.flagged : !item.answer.trim() && !item.flagged)} onClick={() => void submit()}>Submit quiz</Button>
    </div>
  </>;
}

function DeckWorkspace({ base, courseId, id, deck, topics, onUpdate, back }: {
  base: string; courseId: string; id: string; deck?: Deck; topics: Topic[]; onUpdate: () => void; back: () => void;
}) {
  const path = `${base}/decks/${id}`;
  const [offset, setOffset] = useState(0);
  const cards = useResource<Card[]>(`${path}/cards?offset=${offset}`);
  const history = useResource<Review[]>(`${path}/reviews`);
  const [editing, setEditing] = useState<Card | 'new'>();
  const [deleting, setDeleting] = useState<Card>();
  const [editDeck, setEditDeck] = useState(false);
  const [session, setSession] = useState<ReviewSession>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reviewed, setReviewed] = useState<string[]>([]);
  const [time, setTime] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setTime(Date.now()), 15_000);
    return () => window.clearInterval(timer);
  }, []);
  const due = cards.data?.filter((item) => new Date(item.due_at).getTime() <= time
    && item.citations.every((ref) => ref.available) && !reviewed.includes(item.id)) ?? [];
  const current = due[0];

  async function begin() {
    setError('');
    setBusy(true);
    try {
      setSession(await api<ReviewSession>(`${path}/reviews/sessions`, { method: 'POST' }));
      setReviewed([]);
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }
  async function finish() {
    setError('');
    setBusy(true);
    try {
      await api(`${path}/reviews/sessions/${session?.id}/finish`, { method: 'POST' });
      setSession(undefined);
      cards.refresh();
      history.refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }

  return <div className="learning-panel">
    <button type="button" className="text-link" onClick={back}><ArrowLeft size={16} aria-hidden /> Back to decks</button>
    <div className="learning-heading">
      <h3 className="practice-title">{deck?.title ?? 'Flashcard deck'}</h3>
      {!session && <div className="learning-actions">
        {deck && <Button size="small" variant="ghost" onClick={() => setEditDeck(true)}>Edit deck</Button>}
        <Button variant="secondary" size="small" onClick={() => setEditing('new')}>Add card</Button>
        <Button size="small" disabled={busy || !due.length} onClick={() => void begin()}>Review due cards</Button>
      </div>}
    </div>
    <LearningError message={error} />
    {cards.error && <ErrorState message={cards.error} onRetry={cards.refresh} />}
    {!cards.data && cards.loading && <Skeleton />}
    {session ? <>
      {current ? <ReviewCard key={current.id} path={`${path}/reviews/sessions/${session.id}/cards/${current.id}`} courseId={courseId}
        card={current} remaining={due.length} onRated={() => { setReviewed((ids) => [...ids, current.id]); cards.refresh(); history.refresh(); }} />
        : <p role="status" className="learning-notice">You’ve reviewed all available cards in this session.</p>}
      <Button variant="secondary" disabled={busy} onClick={() => void finish()}>Finish review</Button>
    </> : <>
      {cards.data?.length === 0 && <p className="learning-notice">Add the first card to this deck.</p>}
      {!!cards.data?.length && !due.length && <p className="learning-notice">No cards are due on this page.</p>}
      <ul className="learning-list">{cards.data?.map((card) => <li className="learning-row" key={card.id}>
        <div><strong>{card.front}</strong><p className="knowledge-muted">Due {formatDate(card.due_at)}</p>
          {card.citations.some((ref) => !ref.available) && <p className="danger-text">Source changed. Edit this card or replace it.</p>}
        </div>
        <div className="learning-actions"><Button size="small" variant="secondary" onClick={() => setEditing(card)}>Edit card</Button>
          <Button size="small" variant="ghost" className="danger-text" onClick={() => setDeleting(card)}>Delete card</Button></div>
        <details className="job-proposals"><summary>Show back</summary><p>{card.back}</p>
          <Citations courseId={courseId} citations={card.citations} /></details>
      </li>)}</ul>
      <div className="learning-actions">
        {offset > 0 && <Button size="small" variant="ghost" onClick={() => setOffset(offset - 100)}>Previous cards</Button>}
        {cards.data?.length === 100 && <Button size="small" variant="ghost" onClick={() => setOffset(offset + 100)}>More cards</Button>}
      </div>
      <details className="deck-history"><summary>Review history</summary>
        <LearningError message={history.error} />
        {history.data?.length === 0 && <p className="knowledge-muted">No reviews yet.</p>}
        <ul className="learning-list">{history.data?.map((item) => <li key={item.id}>{formatDate(item.reviewed_at)} · {ratingLabel[item.rating]} · next due {formatDate(item.due_at)}</li>)}</ul>
      </details>
    </>}
    {editing && <CardForm path={path} card={editing === 'new' ? undefined : editing} close={() => setEditing(undefined)}
      saved={() => { setEditing(undefined); cards.refresh(); }} />}
    {editDeck && deck && <DeckForm base={base} topics={topics} deck={deck} close={() => setEditDeck(false)}
      saved={() => { setEditDeck(false); onUpdate(); }} />}
    {deleting && <DeleteModal title="Delete card?" description="The card will be removed from the deck. Its review history will remain."
      onClose={() => setDeleting(undefined)} onSettled={cards.refresh} action={() => api(`${path}/cards/${deleting.id}`, { method: 'DELETE' })} />}
  </div>;
}

const ratingLabel: Record<Rating, string> = { again: 'Again', hard: 'Hard', good: 'Good', easy: 'Easy' };
const intervals: Record<Rating, string> = { again: '10 minutes', hard: '1 day', good: '3 days', easy: '7 days' };

function ReviewCard({ path, courseId, card, remaining, onRated }: {
  path: string; courseId: string; card: Card; remaining: number; onRated: () => void;
}) {
  const [revealed, setRevealed] = useState(false);
  const [busy, setBusy] = useState<Rating>();
  const [retry, setRetry] = useState<Rating>();
  const [error, setError] = useState('');
  return <article className="review-card">
    <p className="knowledge-muted">{remaining} due in this session</p>
    <h4>{card.front}</h4>
    {!revealed ? <Button onClick={() => setRevealed(true)}>Reveal answer</Button> : <>
      <p className="review-answer">{card.back}</p>
      <Citations courseId={courseId} citations={card.citations} />
      <div className="learning-actions" aria-label="Rate recall" role="group">
        {(Object.keys(ratingLabel) as Rating[]).map((rating) => <Button key={rating}
          aria-label={ratingLabel[rating]} variant={rating === 'good' ? 'primary' : 'secondary'}
          disabled={!!busy || !!retry && retry !== rating} onClick={async () => {
            setBusy(rating);
            setError('');
            try { await api(path, { method: 'PUT', body: { rating } }); onRated(); }
            catch (cause) { setError(errorText(cause)); setRetry(rating); }
            finally { setBusy(undefined); }
          }}><span>{ratingLabel[rating]} <small>{intervals[rating]}</small></span></Button>)}
      </div>
      <LearningError message={error} />
    </>}
  </article>;
}

function CardForm({ path, card, close, saved }: { path: string; card?: Card; close: () => void; saved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <Dialog title={card ? 'Edit flashcard' : 'Add flashcard'} onClose={close} busy={busy}
    description={card?.citations.length ? 'Editing the text removes its original citation links.' : undefined}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true); setError('');
      try {
        await api(`${path}/cards${card ? `/${card.id}` : ''}`, { method: card ? 'PUT' : 'POST',
          body: { front: fields.get('front'), back: fields.get('back') } });
        saved();
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      <label htmlFor="card-front">Front</label>
      <textarea id="card-front" className="field field-textarea" name="front" required maxLength={1200} defaultValue={card?.front} />
      <label htmlFor="card-back">Back</label>
      <textarea id="card-back" className="field field-textarea" name="back" required maxLength={2400} defaultValue={card?.back} />
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>Save card</Button></div>
    </form>
  </Dialog>;
}

function DeckForm({ base, deck, topics, close, saved }: {
  base: string; deck?: Deck; topics: Topic[]; close: () => void; saved: (deck: Deck) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <Dialog title={deck ? 'Edit deck' : 'New deck'} onClose={close} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true); setError('');
      try {
        const result = await api<Deck>(`${base}/decks${deck ? `/${deck.id}` : ''}`, { method: deck ? 'PUT' : 'POST',
          body: { title: fields.get('title'), topic_id: fields.get('topic') || null } });
        saved(result);
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      <label htmlFor="deck-title">Deck name</label>
      <Input id="deck-title" name="title" required maxLength={120} defaultValue={deck?.title} />
      <label htmlFor="deck-topic">Topic</label>
      <select id="deck-topic" className="field" name="topic" defaultValue={deck?.topic_id ?? ''}>
        <option value="">Course deck</option>{topics.map((topic) => <option value={topic.id} key={topic.id}>{topic.name}</option>)}
      </select>
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>Save deck</Button></div>
    </form>
  </Dialog>;
}
