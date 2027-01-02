'use client';

import { useLocale } from '@/lib/locale';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Layers, ListChecks, Sparkles } from 'lucide-react';
import { api, errorText, formatDate } from '@/lib/api';
import { jobProblem, questionLabel, recallLabel, type Attempt, type AttemptSummary, type Card, type Deck, type Question,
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
  const { t } = useLocale();
  const [section, setSection] = useState<'quiz' | 'cards'>(initial);
  const [newDeck, setNewDeck] = useState(false);
  const mode = open?.kind === 'deck' ? 'cards' : open?.kind === 'attempt' ? 'quiz' : section;
  const quizzes = useResource<Quiz[]>(mode === 'quiz' ? `${base}/quizzes` : null);
  const attempts = useResource<AttemptSummary[]>(mode === 'quiz' ? `${base}/attempts` : null);
  const decks = useResource<Deck[]>(mode === 'cards' ? `${base}/decks` : null);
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

  function back() { setSection(mode); onOpen(); attempts.refresh(); decks.refresh(); quizzes.refresh(); }
  return <section aria-labelledby="practice-heading">
    <div className="learning-heading"><h2 id="practice-heading">{t('Practice', '연습')}</h2>
      <div className="learning-actions">
        <Button variant="secondary" size="small" onClick={() => { onOpen(); setSection('quiz'); }} aria-pressed={mode === 'quiz'}>{t('Quizzes', '퀴즈')}</Button>
        <Button variant="secondary" size="small" onClick={() => { onOpen(); setSection('cards'); }} aria-pressed={mode === 'cards'}>{t('Flashcards', '플래시카드')}</Button>
      </div>
    </div>
    <LearningError message={error} />
    {open?.kind === 'attempt' && <QuizAttempt key={open.id} id={open.id} base={base} courseId={courseId}
      quizzes={quizzes.data ?? []} back={back} retake={start} starting={!!busy} showMistakes={showMistakes} />}
    {open?.kind === 'deck' && <DeckWorkspace key={open.id} base={base} courseId={courseId} id={open.id}
      deck={decks.data?.find((item) => item.id === open.id)} topics={topics} onUpdate={decks.refresh} back={back} />}
    {!open && mode === 'quiz' && <div className="learning-panel">
      <div className="learning-heading"><h3>{t('Course quizzes', '학습 퀴즈')}</h3><Button onClick={() => onGenerate('quiz')}><Sparkles size={16} aria-hidden /> {t('Generate quiz', '퀴즈 생성')}</Button></div>
      {quizzes.error && <ErrorState message={quizzes.error} onRetry={quizzes.refresh} />}
      {!quizzes.data && quizzes.loading && <Skeleton />}
      {quizzes.data?.length === 0 && <EmptyState icon={ListChecks} title={t('No quizzes yet', '아직 퀴즈가 없습니다')} description={t('Generate a quiz from processed materials or a learning topic.', '처리된 자료나 학습 주제로 퀴즈를 생성하세요.')} />}
      <ul className="learning-list">
        {quizzes.data?.map((quiz) => {
          const history = attempts.data?.filter((attempt) => attempt.quiz_id === quiz.id) ?? [];
          const active = history.find((attempt) => attempt.status !== 'submitted');
          return <li key={quiz.id} className="learning-row">
            <div><h4>{quiz.title}</h4><p className="knowledge-muted">{formatDate(quiz.created_at)}</p></div>
            <Button size="small" variant="secondary" disabled={!!busy} onClick={() => {
              if (active) onOpen({ kind: 'attempt', id: active.id }); else void start(quiz.id);
            }}>{active ? t('Resume quiz', '퀴즈 이어서 풀기') : history.length ? t('Retake quiz', '퀴즈 다시 풀기') : t('Start quiz', '퀴즈 시작')}</Button>
            {history.some((item) => item.status === 'submitted') && <details className="job-proposals"><summary>{t('Previous attempts', '이전 응시 기록')}</summary>
              <ul className="learning-list">{history.filter((item) => item.status === 'submitted').map((item) => <li key={item.id}>
                <button type="button" className="text-link" onClick={() => onOpen({ kind: 'attempt', id: item.id })}>
                  {formatDate(item.submitted_at ?? item.created_at)} · {item.score == null ? t('Ungradable', '채점 불가') : `${item.score}%`}
                </button>
              </li>)}</ul>
            </details>}
          </li>;
        })}
      </ul>
      <LearningError message={attempts.error} />
    </div>}
    {!open && mode === 'cards' && <div className="learning-panel">
      <div className="learning-heading"><h3>{t('Flashcard decks', '플래시카드 덱')}</h3><div className="learning-actions">
        <Button variant="secondary" onClick={() => setNewDeck(true)}>{t('New deck', '새 덱')}</Button>
        <Button onClick={() => onGenerate('cards')}><Sparkles size={16} aria-hidden /> {t('Generate flashcards', '플래시카드 생성')}</Button>
      </div></div>
      {decks.error && <ErrorState message={decks.error} onRetry={decks.refresh} />}
      {!decks.data && decks.loading && <Skeleton />}
      {decks.data?.length === 0 && <EmptyState icon={Layers} title={t('No decks yet', '아직 덱이 없습니다')} description={t('Create a deck and add cards, or generate one from the course materials.', '덱에 카드를 직접 추가하거나 학습 자료로 생성하세요.')} />}
      <ul className="learning-list">{decks.data?.map((deck) => <li className="learning-row" key={deck.id}>
        <div><h4>{deck.title}</h4><p className="knowledge-muted">{topics.find((topic) => topic.id === deck.topic_id)?.name ?? t('Course deck', '폴더 덱')}</p></div>
        <Button size="small" variant="secondary" aria-label={`Open deck ${deck.title}`} onClick={() => onOpen({ kind: 'deck', id: deck.id })}>{t('Open deck', '덱 열기')}</Button>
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
  const { t } = useLocale();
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
    <button type="button" className="text-link" onClick={back}><ArrowLeft size={16} aria-hidden /> {t('Back to quizzes', '퀴즈 목록으로 돌아가기')}</button>
    <h3 className="practice-title">{quizzes.find((quiz) => quiz.id === data?.quiz_id)?.title ?? 'Quiz attempt'}</h3>
    {resource.error && <ErrorState message={resource.error} onRetry={refresh} />}
    {!data && resource.loading && <Skeleton />}
    {data?.status === 'grading' && <div className="learning-actions">
      <p role="status">{t('Checking written answers against the rubric…', '채점 기준에 따라 서술형 답안을 확인 중…')}</p>
      {data.grading_job_id && <Button variant="secondary" size="small" disabled={canceling} onClick={async () => {
        setCanceling(true);
        setCancelError('');
        try { await api(`${base}/jobs/${data.grading_job_id}`, { method: 'DELETE' }); refresh(); }
        catch (cause) { setCancelError(errorText(cause)); }
        finally { setCanceling(false); }
      }}>{t('Cancel grading', '채점 취소')}</Button>}
      <LearningError message={cancelError} />
    </div>}
    {data?.status === 'in_progress' && !resource.loading && question && <>
      {data.grading_error && <LearningError message={jobProblem(data.grading_error)} />}
      <QuestionEditor key={question.id} path={path} attempt={data} question={question} index={index}
        onPosition={(position) => { setIndex(position); refresh(); }} onRefresh={refresh} />
    </>}
    {data?.status === 'submitted' && <>
      <div className="score-strip"><div><strong>{data.score == null ? t('Ungradable', '채점 불가') : `${data.score}%`}</strong>
        <span>{data.questions.filter((item) => item.grade && item.grade.awarded_points === item.grade.maximum_points
          && item.grade.maximum_points > 0).length} {t('fully correct', '정답')} · {data.questions.length} {t('questions', '문항')}</span>
      </div><Button variant="secondary" disabled={starting} onClick={() => void retake(data.quiz_id)}>{t('Retake quiz', '퀴즈 다시 풀기')}</Button></div>
      <label className="learning-check"><input type="checkbox" checked={onlyMistakes} onChange={(event) => setOnlyMistakes(event.currentTarget.checked)} /> {t('Show only mistakes and ungradable questions', '오답과 채점 불가 문항만 보기')}</label>
      <p className="knowledge-muted">{t('Rubric grading is an estimate. Flag ambiguous questions during an attempt to exclude them from the score.', '서술형 점수는 추정치입니다. 모호한 문항은 표시하여 점수에서 제외하세요.')}</p>
      <ol className="quiz-results">
        {data.questions.map((item, position) => {
          const grade = item.grade;
          if (!grade || onlyMistakes && grade.maximum_points > 0 && grade.awarded_points === grade.maximum_points) return null;
          const label = !grade.maximum_points ? t('Ungradable', '채점 불가')
            : grade.awarded_points === grade.maximum_points ? t('Correct', '정답')
              : grade.awarded_points ? t('Partial credit', '부분 점수') : t('Incorrect', '오답');
          return <li key={item.id}><details>
            <summary><span>{t(`Question ${position + 1}`, `문항 ${position + 1}`)} · {questionLabel(item.kind, t)}</span><strong>{label}</strong></summary>
            <p className="preserve-lines">{item.prompt}</p>
            <p><strong>{t('Your answer', '내 답안')}</strong> {item.answer || t('Unanswered', '미응답')}</p>
            {!!item.accepted?.length && <p><strong>{t('Expected answer', '예시 답안')}</strong> {item.accepted.join(' / ')}</p>}
            <p><strong>{t('Explanation', '설명')}</strong> {grade.explanation}</p>
            {grade.maximum_points > 0 && <p className="knowledge-muted">{grade.awarded_points}/{grade.maximum_points} {t('points', '점')} · {grade.method === 'rubric' ? t('AI rubric', 'AI 서술형 채점') : t('Objective grading', '객관식 채점')}</p>}
            {!!grade.missing_concepts.length && <p><strong>{t('Missing concepts', '빠진 개념')}</strong> {grade.missing_concepts.join(', ')}</p>}
            {!!grade.misconceptions.length && <p><strong>{t('Misconceptions', '오해한 개념')}</strong> {grade.misconceptions.join(', ')}</p>}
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
  const { t } = useLocale();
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
    if (!window.confirm(t('Submit this attempt? You can review explanations after submission.', '답안을 제출할까요? 제출 후 설명을 확인할 수 있습니다.'))) return;
    const written = attempt.questions.some((item) => item.kind === 'short' &&
      (item.id === question.id ? input.answer : item.answer).trim());
    const consent = written && window.confirm(document.documentElement.lang === 'ko'
      ? '서술형 답안과 참고 자료를 선택한 AI 제공자에 공유해 채점할까요?'
      : 'Share written answers and their study sources with your selected AI provider for grading?');
    setWorking(true);
    try {
      if (!await save()) return;
      requestId.current ??= crypto.randomUUID();
      const result = await api<AttemptSummary>(`${path}/submit`, { method: 'POST',
        body: { request_id: requestId.current, revision: rev.current, consent } });
      if (result.status === 'in_progress') requestId.current = undefined;
      onRefresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setWorking(false); }
  }
  return <>
    <div className="quiz-position">
      <span>{t(`Question ${index + 1} of ${attempt.questions.length}`, `${attempt.questions.length}문항 중 ${index + 1}번`)} · {questionLabel(question.kind, t)}</span>
      <div className="learning-actions" role="group" aria-label={t('Jump to question', '문항으로 이동')}>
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
      </div> : <textarea aria-label={t('Your answer', '내 답안')} className="field field-textarea" maxLength={1500} value={input.answer}
        onChange={(event) => change({ answer: event.currentTarget.value })} />}
      <label className="learning-check"><input type="checkbox" checked={input.flagged}
        onChange={(event) => change({ flagged: event.currentTarget.checked })} /> {t('Flag as ambiguous', '모호한 문항으로 표시')}</label>
    </fieldset>
    <LearningError message={error} />
    <div className="learning-actions quiz-actions">
      <span role="status" className="knowledge-muted">{saving ? t('Saving answer…', '답안 저장 중…') : saved === input ? t('Progress saved', '진행 상황 저장됨') : t('Unsaved answer', '저장되지 않은 답안')}</span>
      {error && saved !== input && <Button variant="ghost" size="small" onClick={() => void save()}>{t('Retry answer save', '답안 저장 재시도')}</Button>}
      {index > 0 && <Button variant="secondary" disabled={working} onClick={() => void move(index - 1)}>{t('Previous', '이전')}</Button>}
      {index + 1 < attempt.questions.length && <Button variant="secondary" disabled={working} onClick={() => void move(index + 1)}>{t('Next question', '다음 문항')}</Button>}
      <Button disabled={working || attempt.questions.every((item) => item.id === question.id
        ? !input.answer.trim() && !input.flagged : !item.answer.trim() && !item.flagged)} onClick={() => void submit()}>{t('Submit quiz', '퀴즈 제출')}</Button>
    </div>
  </>;
}

function DeckWorkspace({ base, courseId, id, deck, topics, onUpdate, back }: {
  base: string; courseId: string; id: string; deck?: Deck; topics: Topic[]; onUpdate: () => void; back: () => void;
}) {
  const { t } = useLocale();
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
    <button type="button" className="text-link" onClick={back}><ArrowLeft size={16} aria-hidden /> {t('Back to decks', '덱 목록으로 돌아가기')}</button>
    <div className="learning-heading">
      <h3 className="practice-title">{deck?.title ?? t('Flashcard deck', '플래시카드 덱')}</h3>
      {!session && <div className="learning-actions">
        {deck && <Button size="small" variant="ghost" onClick={() => setEditDeck(true)}>{t('Edit deck', '덱 편집')}</Button>}
        <Button variant="secondary" size="small" onClick={() => setEditing('new')}>{t('Add card', '카드 추가')}</Button>
        <Button size="small" disabled={busy || !due.length} onClick={() => void begin()}>{t('Review due cards', '복습할 카드 보기')}</Button>
      </div>}
    </div>
    <LearningError message={error} />
    {cards.error && <ErrorState message={cards.error} onRetry={cards.refresh} />}
    {!cards.data && cards.loading && <Skeleton />}
    {session ? <>
      {current ? <ReviewCard key={current.id} path={`${path}/reviews/sessions/${session.id}/cards/${current.id}`} courseId={courseId}
        card={current} remaining={due.length} onRated={() => { setReviewed((ids) => [...ids, current.id]); cards.refresh(); history.refresh(); }} />
        : <p role="status" className="learning-notice">{t('You’ve reviewed all available cards in this session.', '이번 세션에서 복습할 카드를 모두 확인했습니다.')}</p>}
      <Button variant="secondary" disabled={busy} onClick={() => void finish()}>{t('Finish review', '복습 완료')}</Button>
    </> : <>
      {cards.data?.length === 0 && <p className="learning-notice">{t('Add the first card to this deck.', '이 덱에 첫 카드를 추가하세요.')}</p>}
      {!!cards.data?.length && !due.length && <p className="learning-notice">{t('No cards are due on this page.', '이 페이지에 복습할 카드가 없습니다.')}</p>}
      <ul className="learning-list">{cards.data?.map((card) => <li className="learning-row" key={card.id}>
        <div><strong>{card.front}</strong><p className="knowledge-muted">{t('Due', '복습 예정')} {formatDate(card.due_at)}</p>
          {card.citations.some((ref) => !ref.available) && <p className="danger-text">{t('Source changed. Edit this card or replace it.', '참고 자료가 변경되었습니다. 카드를 수정하거나 교체하세요.')}</p>}
        </div>
        <div className="learning-actions"><Button size="small" variant="secondary" onClick={() => setEditing(card)}>{t('Edit card', '카드 수정')}</Button>
          <Button size="small" variant="ghost" className="danger-text" onClick={() => setDeleting(card)}>{t('Delete card', '카드 삭제')}</Button></div>
        <details className="job-proposals"><summary>{t('Show back', '뒷면 보기')}</summary><p>{card.back}</p>
          <Citations courseId={courseId} citations={card.citations} /></details>
      </li>)}</ul>
      <div className="learning-actions">
        {offset > 0 && <Button size="small" variant="ghost" onClick={() => setOffset(offset - 100)}>{t('Previous cards', '이전 카드')}</Button>}
        {cards.data?.length === 100 && <Button size="small" variant="ghost" onClick={() => setOffset(offset + 100)}>{t('More cards', '카드 더 보기')}</Button>}
      </div>
      <details className="deck-history"><summary>{t('Review history', '복습 기록')}</summary>
        <LearningError message={history.error} />
        {history.data?.length === 0 && <p className="knowledge-muted">{t('No reviews yet.', '아직 복습 기록이 없습니다.')}</p>}
        <ul className="learning-list">{history.data?.map((item) => <li key={item.id}>{formatDate(item.reviewed_at)} · {recallLabel(item.rating, t)} · {t('next due', '다음 복습')} {formatDate(item.due_at)}</li>)}</ul>
      </details>
    </>}
    {editing && <CardForm path={path} card={editing === 'new' ? undefined : editing} close={() => setEditing(undefined)}
      saved={() => { setEditing(undefined); cards.refresh(); }} />}
    {editDeck && deck && <DeckForm base={base} topics={topics} deck={deck} close={() => setEditDeck(false)}
      saved={() => { setEditDeck(false); onUpdate(); }} />}
    {deleting && <DeleteModal title={t('Delete card?', '카드를 삭제할까요?')} description={t('The card will be removed from the deck. Its review history will remain.', '덱에서 카드를 삭제합니다. 복습 기록은 유지됩니다.')}
      onClose={() => setDeleting(undefined)} onSettled={cards.refresh} action={() => api(`${path}/cards/${deleting.id}`, { method: 'DELETE' })} />}
  </div>;
}

const ratingLabel: Record<Rating, string> = { again: 'Again', hard: 'Hard', good: 'Good', easy: 'Easy' };
const intervals: Record<Rating, string> = { again: '10 minutes', hard: '1 day', good: '3 days', easy: '7 days' };

function ReviewCard({ path, courseId, card, remaining, onRated }: {
  path: string; courseId: string; card: Card; remaining: number; onRated: () => void;
}) {
  const { t } = useLocale();
  const [revealed, setRevealed] = useState(false);
  const [busy, setBusy] = useState<Rating>();
  const [retry, setRetry] = useState<Rating>();
  const [error, setError] = useState('');
  return <article className="review-card">
    <p className="knowledge-muted">{t(`${remaining} due in this session`, `이번 복습에서 ${remaining}개 남음`)}</p>
    <h4>{card.front}</h4>
    {!revealed ? <Button onClick={() => setRevealed(true)}>{t('Reveal answer', '답 보기')}</Button> : <>
      <p className="review-answer">{card.back}</p>
      <Citations courseId={courseId} citations={card.citations} />
      <div className="learning-actions" aria-label={t('Rate recall', '기억 정도 평가')} role="group">
        {(Object.keys(ratingLabel) as Rating[]).map((rating) => <Button key={rating}
          aria-label={recallLabel(rating, t)} variant={rating === 'good' ? 'primary' : 'secondary'}
          disabled={!!busy || !!retry && retry !== rating} onClick={async () => {
            setBusy(rating);
            setError('');
            try { await api(path, { method: 'PUT', body: { rating } }); onRated(); }
            catch (cause) { setError(errorText(cause)); setRetry(rating); }
            finally { setBusy(undefined); }
          }}><span>{recallLabel(rating, t)} <small>{t(intervals[rating], { again: '10분', hard: '1일', good: '3일', easy: '7일' }[rating])}</small></span></Button>)}
      </div>
      <LearningError message={error} />
    </>}
  </article>;
}

function CardForm({ path, card, close, saved }: { path: string; card?: Card; close: () => void; saved: () => void }) {
  const { t } = useLocale();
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
      <label htmlFor="card-front">{t('Front', '앞면')}</label>
      <textarea id="card-front" className="field field-textarea" name="front" required maxLength={1200} defaultValue={card?.front} />
      <label htmlFor="card-back">{t('Back', '뒷면')}</label>
      <textarea id="card-back" className="field field-textarea" name="back" required maxLength={2400} defaultValue={card?.back} />
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{t('Save card', '카드 저장')}</Button></div>
    </form>
  </Dialog>;
}

function DeckForm({ base, deck, topics, close, saved }: {
  base: string; deck?: Deck; topics: Topic[]; close: () => void; saved: (deck: Deck) => void;
}) {
  const { t } = useLocale();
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
      <label htmlFor="deck-title">{t('Deck name', '덱 이름')}</label>
      <Input id="deck-title" name="title" required maxLength={120} defaultValue={deck?.title} />
      <label htmlFor="deck-topic">{t('Topic', '주제')}</label>
      <select id="deck-topic" className="field" name="topic" defaultValue={deck?.topic_id ?? ''}>
        <option value="">{t(t('Course deck', '폴더 덱'), '폴더 덱')}</option>{topics.map((topic) => <option value={topic.id} key={topic.id}>{topic.name}</option>)}
      </select>
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{t('Save deck', '덱 저장')}</Button></div>
    </form>
  </Dialog>;
}
