'use client';

import Link from 'next/link';
import { useState } from 'react';
import { ClipboardCheck } from 'lucide-react';
import { useLocale } from '@/lib/locale';
import type { Citation } from '@/lib/learning';
import { useResource } from '@/lib/use-resource';
import { Button } from '../ui/button';
import { EmptyState, ErrorState, Skeleton } from '../states';
import { Citations } from './shared';

interface Mistake {
  attempt_id: string;
  question_id: string;
  prompt: string;
  answer: string;
  accepted: string[];
  explanation: string;
  topic: string;
  objective: string | null;
  citations: Citation[];
  grade: { awarded_points: number; maximum_points: number; explanation: string; misconceptions: string[]; missing_concepts: string[] };
}

export function Mistakes({ courseId }: { courseId: string }) {
  const { t } = useLocale();
  const [offset, setOffset] = useState(0);
  const history = useResource<Mistake[]>(`/courses/${courseId}/learning/mistakes?offset=${offset}`);
  return <section aria-labelledby="mistakes-heading">
    <div className="section-title"><h2 id="mistakes-heading">{t('Mistake Notebook', '오답 노트')}</h2></div>
    {history.error && <ErrorState message={history.error} onRetry={history.refresh} />}
    {!history.data && history.loading && <Skeleton />}
    {history.data?.length === 0 && <EmptyState icon={ClipboardCheck} title={t('No mistakes to review', '복습할 오답이 없습니다')}
      description={t('Incorrect and partially correct answers appear after you submit a quiz.', '퀴즈를 제출하면 오답과 부분 정답이 표시됩니다.')} />}
    <ul className="learning-list">{history.data?.map((mistake) =>
      <li className="learning-panel" key={`${mistake.attempt_id}:${mistake.question_id}`}>
        <div className="learning-heading">
          <h3>{mistake.prompt}</h3><span>{mistake.grade.awarded_points} / {mistake.grade.maximum_points}</span>
        </div>
        <p className="knowledge-muted">{mistake.topic}{mistake.objective ? ` · ${mistake.objective}` : ''}</p>
        <dl className="mistake-details">
          <dt>{t('Your answer', '제출한 답')}</dt><dd>{mistake.answer || t('Skipped', '미응답')}</dd>
          <dt>{t('Accepted answers', '정답')}</dt><dd>{mistake.accepted.join(' / ')}</dd>
        </dl>
        <p>{mistake.grade.explanation}</p>
        {mistake.explanation !== mistake.grade.explanation && <p>{mistake.explanation}</p>}
        {!!mistake.grade.misconceptions.length && <ul>{mistake.grade.misconceptions.map((text) => <li key={text}>{text}</li>)}</ul>}
        {!!mistake.grade.missing_concepts.length && <p>{mistake.grade.missing_concepts.join(' · ')}</p>}
        <Citations courseId={courseId} citations={mistake.citations} />
        <Link className="text-link" href={`?section=practice&kind=attempt&item=${mistake.attempt_id}&view=mistakes`}>{t('Review quiz answers', '퀴즈 답안 복습')}</Link>
      </li>)}</ul>
    <div className="page-actions">
      {offset > 0 && <Button size="small" variant="secondary" onClick={() => setOffset((value) => value - 50)}>{t('Previous', '이전')}</Button>}
      {history.data?.length === 50 && <Button size="small" variant="secondary" onClick={() => setOffset((value) => value + 50)}>{t('Next', '다음')}</Button>}
    </div>
  </section>;
}
