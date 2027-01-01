'use client';

import { useState, type FormEvent } from 'react';
import Link from 'next/link';
import { api, errorText, type Course } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { folderHref } from '../library-workspace';
import { ErrorState, Skeleton } from '../states';
import { Button } from '../ui/button';
import { Input } from '../ui/input';

interface Settings {
  starts_on: string;
  exam_on: string;
  minutes_per_day: number;
  session_minutes: number;
  folder_ids: string[];
}
type Task = {
  id: string; folder_id: string; topic_id: string | null; title: string; reason: 'review' | 'coverage' | 'materials' | 'recall';
  score: number | null; first_questions: number; day: string; minutes: number;
  status: 'proposed' | 'accepted' | 'dismissed' | 'completed';
};
type Plan = { revision: number; input: Settings; tasks: Task[] };

export function StudyPlan({ folders }: { folders: Course[] }) {
  const { t } = useLocale();
  const resource = useResource<Plan | null>('/study-plan');
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const plan = resource.data;
  const saved = plan?.input;

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending('generate');
    setError('');
    try {
      await api('/study-plan', { method: 'POST', body: {
        starts_on: form.get('starts'), exam_on: form.get('exam'),
        minutes_per_day: Number(form.get('minutes')), session_minutes: Number(form.get('session')),
        folder_ids: form.getAll('folder'), revision: plan?.revision ?? 0,
      } });
      resource.refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setPending(''); }
  }

  async function saveTask(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    if (!plan) return;
    const form = new FormData(event.currentTarget);
    setPending(id);
    setError('');
    try {
      await api(`/study-plan/tasks/${id}`, { method: 'PUT', body: {
        title: form.get('title'), day: form.get('day'), status: form.get('status'), revision: plan.revision,
      } });
      resource.refresh();
    } catch (cause) { setError(errorText(cause)); }
    finally { setPending(''); }
  }
  return <section className="learning-panel study-plan" aria-labelledby="plan-heading">
    <h2 id="plan-heading">{t('Study plan', '학습 계획')}</h2>
    {resource.error && <ErrorState message={resource.error} onRetry={resource.refresh} />}
    {error && <ErrorState message={error} onRetry={resource.refresh} />}
    {resource.loading && resource.data === undefined && <Skeleton />}
    {!folders.length && <p>{t('Create a folder before generating a study plan.', '학습 계획을 만들려면 폴더를 먼저 만드세요.')}</p>}
    {folders.length > 0 && resource.data !== undefined && <details>
      <summary>{plan ? t('Regenerate plan', '계획 다시 만들기') : t('Create an exam plan', '시험 계획 만들기')}</summary>
      <form className="editor-form" key={saved?.exam_on ?? 'new'} onSubmit={generate}>
        <div className="plan-fields">
          <label>{t('Start date', '시작 날짜')}<Input name="starts" type="date" required defaultValue={saved?.starts_on} /></label>
          <label>{t('Exam date', '시험 날짜')}<Input name="exam" type="date" required defaultValue={saved?.exam_on} /></label>
          <label>{t('Daily study minutes', '하루 학습 시간(분)')}<Input name="minutes" type="number" min={15} max={480} required defaultValue={saved?.minutes_per_day ?? 60} /></label>
          <label>{t('Minutes per session', '회당 학습 시간(분)')}<Input name="session" type="number" min={10} max={120} required defaultValue={saved?.session_minutes ?? 25} /></label>
        </div>
        <fieldset className="learning-checkboxes"><legend>{t('Folders (select up to eight)', '폴더(최대 8개)')}</legend>
          {folders.map((folder) => <label key={folder.id}><input name="folder" type="checkbox" value={folder.id}
            defaultChecked={saved?.folder_ids.includes(folder.id) ?? false} /> {folder.title}</label>)}
        </fieldset>
        {plan && <p className="knowledge-muted">{t('Regenerating replaces the tasks in this plan.', '계획을 다시 만들면 현재 작업이 교체됩니다.')}</p>}
        <Button type="submit" disabled={!!pending || resource.loading}>{t('Generate plan', '계획 생성')}</Button>
      </form>
    </details>}
    {!!plan?.tasks.length && <ul className="learning-list plan-task-list">
      {plan.tasks.toSorted((a, b) => a.day.localeCompare(b.day)).map((task) => <li key={task.id} className="learning-row">
        <div><strong>{task.title}</strong><p className="knowledge-muted">{task.day} · {task.minutes} {t('min', '분')} ·
          {' '}{t({ proposed: 'Proposed', accepted: 'Accepted', dismissed: 'Rejected', completed: 'Completed' }[task.status],
            { proposed: '제안됨', accepted: '수락됨', dismissed: '거절됨', completed: '완료됨' }[task.status])}</p>
          <p>{task.reason === 'review' ? t(`Review this topic after a mastery estimate of ${task.score}/100.`, `숙달도 추정치가 ${task.score}/100인 주제를 복습하세요.`) :
            task.reason === 'coverage' ? t(`Practice this topic with more questions. It has ${task.first_questions} first-attempt results.`,
              `이 주제의 첫 시도 기록은 ${task.first_questions}개입니다. 더 많은 문항으로 연습하세요.`) :
              task.reason === 'recall' ? t('Review previously assessed concepts from this topic.', '이 주제에서 평가받은 개념을 복습하세요.') :
                t('Review the folder materials and identify its study topics.', '폴더 자료를 검토하고 학습 주제를 정리하세요.')}</p>
        </div>
        <Link className="text-link" href={`${folderHref(task.folder_id)}${task.topic_id ? '?section=progress' : ''}`}>{t('Open folder', '폴더 열기')}</Link>
        <details><summary>{t('Edit task', '작업 편집')}</summary>
          <form className="editor-form" key={plan.revision} onSubmit={(event) => void saveTask(event, task.id)}>
            <label>{t('Title', '제목')}<Input name="title" defaultValue={task.title} required maxLength={100} /></label>
            <label>{t('Date', '날짜')}<Input name="day" type="date" defaultValue={task.day} required /></label>
            <label>{t('Status', '상태')}<select className="field" name="status" defaultValue={task.status}>
              <option value="proposed">{t('Proposed', '제안됨')}</option><option value="accepted">{t('Accepted', '수락됨')}</option>
              <option value="dismissed">{t('Rejected', '거절됨')}</option><option value="completed">{t('Completed', '완료됨')}</option>
            </select></label>
            <Button type="submit" size="small" disabled={!!pending || resource.loading}>{t('Save task', '작업 저장')}</Button>
          </form>
        </details>
      </li>)}
    </ul>}
  </section>;
}
