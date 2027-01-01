'use client';

import Link from 'next/link';
import { ChevronRight, Folder } from 'lucide-react';
import type { Course } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { folderHref, StudyActivity, TrashWorkspace } from './library-workspace';
import { ErrorState, Skeleton } from './states';
import { StudyPlan } from './learning/study-plan';

const sections = {
  notes: ['Notes', '노트', 'notebook'],
  practice: ['Quizzes and Practice', '퀴즈 및 연습', 'practice'],
  flashcards: ['Flashcards', '플래시카드', 'practice&view=cards'],
  mistakes: ['Mistake Notebook', '오답 노트', 'mistakes'],
  tutor: ['AI Tutor', 'AI 튜터', 'tutor'],
  progress: ['Study Progress', '학습 진도', 'progress'],
} as const;

export function StudyIndex({ section }: { section: keyof typeof sections | 'trash' }) {
  if (section === 'trash') return <TrashWorkspace />;
  return <StudyResources section={section} />;
}

function StudyResources({ section }: { section: keyof typeof sections }) {
  const { t } = useLocale();
  const folders = useResource<Course[]>('/folders');
  const [name, korean, target] = sections[section];
  const kind = section === 'notes' ? 'note' : section === 'flashcards' ? 'deck' : section === 'practice' ? 'attempt' : undefined;
  return <>
    <div className="page-title"><h1>{t(name, korean)}</h1></div>
    {kind && <StudyActivity kind={kind} />}
    {section === 'progress' && folders.data && <StudyPlan folders={folders.data} />}
    <div className="section-title"><h2>{t('Study by folder', '폴더별 학습')}</h2></div>
    {folders.error && <ErrorState message={folders.error} onRetry={folders.refresh} status={folders.status} requestId={folders.requestId} />}
    {!folders.data && folders.loading && <Skeleton />}
    {folders.data?.length === 0 && <Link className="text-link" href="/workspace/courses">{t('Create a folder in My Library', '내 자료실에서 폴더 만들기')}</Link>}
    {!!folders.data?.length && <ul className="workspace-list">{folders.data.map((folder) => <li key={folder.id}>
      <Link href={`${folderHref(folder.id)}?section=${target}`}><span className="file-icon"><Folder size={18} aria-hidden /></span>
        <strong>{folder.title}</strong><ChevronRight size={17} aria-hidden /></Link>
    </li>)}</ul>}
  </>;
}
