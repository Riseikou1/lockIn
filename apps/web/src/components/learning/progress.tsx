'use client';

import { useState } from 'react';
import { ChartNoAxesColumnIncreasing, Plus, Sparkles } from 'lucide-react';
import { api, errorText, formatDate, type Material } from '@/lib/api';
import type { GenerateFrom, Mastery, Progress as ProgressData, Topic } from '@/lib/learning';
import { useResource } from '@/lib/use-resource';
import { recallLabel } from '@/lib/learning';
import { useLocale } from '@/lib/locale';
import { DeleteModal } from '../course-modal';
import { Dialog } from '../dialog';
import { EmptyState, ErrorState, Skeleton } from '../states';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Citations, LearningError } from './shared';

const levels: Record<Mastery['level'], string> = {
  no_evidence: 'No assessment evidence', weak: 'Weak understanding', developing: 'Developing understanding',
  proficient: 'Proficient understanding', strong: 'Strong understanding',
};

export function Progress({ base, courseId, topics, files, onChange, onGenerate, onAttempt }: {
  base: string; courseId: string; topics: Topic[]; files: Material[]; onChange: () => void;
  onGenerate: (from: GenerateFrom) => void; onAttempt: (id: string) => void;
}) {
  const { t } = useLocale();
  const progress = useResource<ProgressData>(`${base}/progress`);
  const [form, setForm] = useState<Topic | 'new'>();
  const [archive, setArchive] = useState<Topic>();
  const [merge, setMerge] = useState<Topic>();
  const [sort, setSort] = useState<'needs' | 'name'>('needs');
  const data = progress.data;
  const rows = [...(data?.topics ?? [])].sort((left, right) => sort === 'name'
    ? left.name.localeCompare(right.name) : (left.score ?? -1) - (right.score ?? -1) || left.name.localeCompare(right.name));
  const recommendations = [...(data?.topics ?? [])].filter((item) => item.score == null || item.score < 65 || item.first_objective < 5)
    .sort((a, b) => Number(a.score == null) - Number(b.score == null) || (a.score ?? 0) - (b.score ?? 0) ||
      a.first_objective - b.first_objective || a.id.localeCompare(b.id)).slice(0, 3);
  function refresh() { onChange(); progress.refresh(); }

  return <section aria-labelledby="progress-heading">
    <div className="learning-heading"><h2 id="progress-heading">{t('Learning progress', '학습 진도')}</h2>
      <div className="learning-actions">
        <Button variant="secondary" onClick={() => onGenerate({ kind: 'topics' })}><Sparkles size={16} aria-hidden /> {t('Extract topics', '주제 추출')}</Button>
        <Button onClick={() => setForm('new')}><Plus size={16} aria-hidden /> {t('New topic', '새 주제')}</Button>
      </div>
    </div>
    {progress.error && <ErrorState message={progress.error} onRetry={progress.refresh} />}
    {!data && progress.loading && <Skeleton />}
    {data && <>
      <div className="progress-overview">
        <ChartNoAxesColumnIncreasing aria-hidden />
        <div><h3>{t('Course mastery estimate', '폴더 숙달도 추정')}</h3><strong>{data.course_score == null ? t('Awaiting assessment', '평가 대기 중') : `${data.course_score} / 100`}</strong></div>
        <p>{t(`${data.assessed_topics} of ${data.total_topics} topics assessed`, `주제 ${data.total_topics}개 중 ${data.assessed_topics}개 평가 완료`)}</p>
      </div>
      {!!recommendations.length && <section className="learning-panel" aria-labelledby="next-practice">
        <h3 id="next-practice">{t('Recommended practice', '추천 연습')}</h3>
        <ul className="learning-list">{recommendations.map((item) => <li className="learning-row" key={item.id}>
          <div><strong>{item.name}</strong><p>{item.score == null ? t('This topic has no first-attempt objective results.', '이 주제의 첫 시도 객관식 평가 기록이 없습니다.') :
            item.score < 65 ? t(`First-attempt mastery is estimated at ${item.score}/100.`, `첫 시도 숙달도 추정치는 ${item.score}/100입니다.`) :
              t(`Only ${item.first_objective} distinct questions assessed this topic.`, `이 주제에서 서로 다른 문항 ${item.first_objective}개가 평가되었습니다.`)}</p></div>
          <Button size="small" variant="secondary" onClick={() => onGenerate({ kind: 'quiz', topic: item.id })}>{t('Generate practice', '연습 만들기')}</Button>
        </li>)}</ul>
      </section>}
      <div className="learning-heading"><h3>{t('Topic mastery', '주제별 숙달도')}</h3>
        <div className="learning-sort"><label htmlFor="topic-sort">{t('Sort by', '정렬 기준')}</label>
          <select id="topic-sort" className="knowledge-select" value={sort} onChange={(event) => setSort(event.currentTarget.value as 'needs' | 'name')}>
            <option value="needs">{t('Needs practice', '연습 필요')}</option><option value="name">{t('Topic name', '주제 이름')}</option>
          </select>
        </div>
      </div>
      {!rows.length && <EmptyState icon={ChartNoAxesColumnIncreasing} title={t('No learning topics yet', '아직 학습 주제가 없습니다')}
        description={t('Add a topic and its objectives to track practice for this course.', '학습 주제와 목표를 추가하여 연습 기록을 추적하세요.')} />}
      <ul className="learning-list mastery-list">{rows.map((item) => {
        const topic = topics.find((candidate) => candidate.id === item.id);
        return <li key={item.id} className="learning-panel mastery-topic">
          <div className="learning-heading"><div><h4>{item.name}</h4><p className="knowledge-muted">{levels[item.level]}{item.score != null ? ` · ${item.score}/100` : ''}</p></div>
            <Button size="small" variant="secondary" onClick={() => onGenerate({ kind: 'quiz', topic: item.id })}>{t('Practice topic', '주제 연습')}</Button>
          </div>
          {item.score != null && <progress value={item.score} max={100} aria-label={`${item.name} mastery`} />}
          <p className="knowledge-muted">{t(`${item.graded_questions} graded questions · ${item.attempts} attempts · ${item.review_count} card reviews`, `채점 ${item.graded_questions}문항 · 응시 ${item.attempts}회 · 카드 복습 ${item.review_count}회`)}</p>
          <p className="knowledge-muted">{item.first_objective} {t('first-attempt objective', '첫 시도 객관식')} · {item.repeated_questions} {t('repeated', '반복')} ·
            {' '}{item.rubric_questions} {t('rubric-graded', '루브릭 채점')} · {item.flagged_questions} {t('flagged', '신고')} · {item.ungradable_questions} {t('ungradable', '채점 불가')}</p>
          <p className="knowledge-muted">{item.last_assessment ? `Last assessment ${formatDate(item.last_assessment)}` : t('No completed assessment', '완료한 평가 없음')}
            {item.last_practice ? ` · Last practice ${formatDate(item.last_practice)}` : ''}</p>
          <details><summary>{t('Evidence and topic details', '학습 근거 및 주제 정보')}</summary>
            {topic?.parent_id && <p className="knowledge-muted">{t('Parent topic', '상위 주제')} {topics.find((parent) => parent.id === topic.parent_id)?.name}</p>}
            {topic?.description && <p>{topic.description}</p>}
            {!!topic?.objectives.length && <ul className="topic-objectives">
              {topic.objectives.map((objective) => <li key={objective.id}>{objective.description}</li>)}
            </ul>}
            {item.quiz_average != null && <p>{t('Weighted quiz performance', '가중 퀴즈 성과')} {Math.round(item.quiz_average * 100)}%</p>}
            {item.review_average != null && <p>{t('Self-rated recall', '기억 정도 자기 평가')} {Math.round(item.review_average * 100)}%</p>}
            <Citations courseId={courseId} citations={topic?.citations ?? []} />
            <div className="learning-actions">
              <Button size="small" variant="ghost" onClick={() => onGenerate({ kind: 'notes', topic: item.id })}>{t('Generate notes', '노트 생성')}</Button>
              <Button size="small" variant="ghost" onClick={() => onGenerate({ kind: 'cards', topic: item.id })}>{t('Generate flashcards', '플래시카드 생성')}</Button>
              {topic && <>
                <Button size="small" variant="ghost" onClick={() => setForm(topic)}>{t('Edit topic', '주제 편집')}</Button>
                {topics.length > 1 && <Button size="small" variant="ghost" onClick={() => setMerge(topic)}>{t('Merge topic', '주제 병합')}</Button>}
                <Button size="small" variant="ghost" className="danger-text" onClick={() => setArchive(topic)}>{t('Remove topic', '주제 제거')}</Button>
              </>}
            </div>
          </details>
        </li>;
      })}</ul>
      <p className="knowledge-muted mastery-explanation">{t(
        `Mastery v${data.version} uses the first objectively graded exposure to each distinct question. Difficulty affects the weights. Reports of ambiguous questions remain visible in coverage. Rubric grades, repeated practice, and flashcard confidence are shown separately.`,
        `숙달도 v${data.version}는 서로 다른 문항의 첫 객관 채점 결과를 사용하며 난이도에 따라 가중치를 적용합니다. 신고 문항은 평가 범위에 표시됩니다. 루브릭 채점, 반복 연습, 플래시카드 자신감은 별도로 표시됩니다.`,
      )}</p>
      <div className="progress-history">
        <section className="learning-panel" aria-labelledby="quiz-history">
          <h3 id="quiz-history">{t('Quiz history', '퀴즈 기록')}</h3>
          {!data.attempts.length && <p className="knowledge-muted">{t('Submitted attempts will appear here.', '제출한 응시 기록이 여기에 표시됩니다.')}</p>}
          <ul className="learning-list">{data.attempts.map((item) => <li key={item.id} className="learning-row">
            <div><strong>{item.title}</strong><p className="knowledge-muted">{formatDate(item.submitted_at)} · {item.score == null ? t('Ungradable', '채점 불가') : `${item.score}%`}</p></div>
            <Button size="small" variant="ghost" onClick={() => onAttempt(item.id)}>{t('Review attempt', '응시 기록 확인')}</Button>
          </li>)}</ul>
        </section>
        <section className="learning-panel" aria-labelledby="flashcard-history">
          <h3 id="flashcard-history">{t('Flashcard activity', '플래시카드 활동')}</h3>
          {!data.reviews.length && <p className="knowledge-muted">{t('Card ratings will appear after a review.', '복습 후 카드 평가 결과가 표시됩니다.')}</p>}
          <ul className="learning-list">{data.reviews.map((item) => <li key={item.id} className="learning-row">
            <div><strong>{item.title}</strong><p className="knowledge-muted">{formatDate(item.reviewed_at)} · {t('next due', '다음 복습')} {formatDate(item.due_at)}</p></div>
            <span className="rating-label">{recallLabel(item.rating, t)}</span>
          </li>)}</ul>
        </section>
      </div>
    </>}
    {form && <TopicForm base={base} topics={topics} files={files} topic={form === 'new' ? undefined : form}
      close={() => setForm(undefined)} saved={() => { setForm(undefined); refresh(); }} />}
    {merge && <MergeForm base={base} topic={merge} topics={topics} close={() => setMerge(undefined)}
      saved={() => { setMerge(undefined); refresh(); }} />}
    {archive && <DeleteModal title={t('Remove topic?', '주제를 제거할까요?')} description={t('This hides the topic from progress and future generation. Existing practice history is retained.', '학습 진도와 새 생성 작업에서 주제를 숨깁니다. 기존 연습 기록은 유지됩니다.')}
      onClose={() => setArchive(undefined)} onSettled={refresh} action={() => api(`${base}/topics/${archive.id}`, { method: 'DELETE' })} />}
  </section>;
}

function TopicForm({ base, topic, topics, files, close, saved }: {
  base: string; topic?: Topic; topics: Topic[]; files: Material[]; close: () => void; saved: () => void;
}) {
  const { t } = useLocale();
  const [sources, setSources] = useState<string[] | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <Dialog title={topic ? t('Edit topic', '주제 편집') : t('New topic', '새 주제')} onClose={close} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true); setError('');
      try {
        await api(`${base}/topics${topic ? `/${topic.id}` : ''}`, { method: topic ? 'PUT' : 'POST', body: {
          name: fields.get('name'), description: fields.get('description'), parent_id: fields.get('parent') || null,
          objectives: String(fields.get('objectives')).split('\n').map((line) => line.trim()).filter(Boolean), source_ids: sources,
        } });
        saved();
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      <label htmlFor="topic-name">{t('Topic name', '주제 이름')}</label>
      <Input id="topic-name" name="name" required maxLength={100} defaultValue={topic?.name} />
      <label htmlFor="topic-description">{t('Description', '설명')}</label>
      <textarea id="topic-description" className="field field-textarea" name="description" maxLength={1000} defaultValue={topic?.description} />
      <label htmlFor="topic-parent">{t('Parent topic', '상위 주제')} <small>{t('optional', '선택 사항')}</small></label>
      <select id="topic-parent" className="field" name="parent" defaultValue={topic?.parent_id ?? ''}>
        <option value="">{t('None', '없음')}</option>{topics.filter((entry) => entry.id !== topic?.id).map((entry) => <option value={entry.id} key={entry.id}>{entry.name}</option>)}
      </select>
      <label htmlFor="topic-objectives">{t('Learning objectives', '학습 목표')} <small>{t('one per line', '한 줄에 하나씩')}</small></label>
      <textarea id="topic-objectives" className="field field-textarea" name="objectives" maxLength={3855}
        defaultValue={topic?.objectives.map((objective) => objective.description).join('\n')} />
      <fieldset className="learning-fieldset"><legend>{t('Associated materials', '관련 자료')}</legend>
        {files.filter((file) => file.status === 'uploaded' && file.processing?.has_preview).map((file) => {
          const prior = sources ?? [...new Set(topic?.citations.filter((ref) => ref.available).map((ref) => ref.material_id) ?? [])];
          return <label key={file.id}><input type="checkbox" checked={prior.includes(file.id)}
            onChange={(event) => setSources(event.currentTarget.checked ? [...prior, file.id].slice(0, 16) : prior.filter((id) => id !== file.id))} /> {file.display_name}</label>;
        })}
      </fieldset>
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{t('Save topic', '주제 저장')}</Button></div>
    </form>
  </Dialog>;
}

function MergeForm({ base, topic, topics, close, saved }: {
  base: string; topic: Topic; topics: Topic[]; close: () => void; saved: () => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <Dialog title={t('Merge topic', '주제 병합')} description={`Move ${topic.name}’s sources, objectives, and practice history into another topic.`} onClose={close} busy={busy}>
    <form className="editor-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true); setError('');
      try {
        await api(`${base}/topics/${topic.id}/merge`, { method: 'POST', body: { target_id: fields.get('target') } });
        saved();
      } catch (cause) { setError(errorText(cause)); }
      finally { setBusy(false); }
    }}>
      <label htmlFor="merge-target">{t('Destination topic', '대상 주제')}</label>
      <select className="field" id="merge-target" name="target" required defaultValue="">
        <option value="" disabled>{t('Choose a topic', '주제 선택')}</option>
        {topics.filter((item) => item.id !== topic.id).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <LearningError message={error} />
      <div className="dialog-actions"><Button type="submit" disabled={busy}>{t('Merge topics', '주제 병합')}</Button></div>
    </form>
  </Dialog>;
}
