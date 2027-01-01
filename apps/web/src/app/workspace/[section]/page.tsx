import { notFound, redirect } from 'next/navigation';
import { StudyIndex } from '@/components/study-index';

export default async function Page({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (section === 'tutor') redirect('/workspace/chat');
  if (section === 'trash') redirect('/workspace/courses');
  if (section !== 'notes' && section !== 'practice' && section !== 'flashcards' && section !== 'mistakes' &&
      section !== 'study' && section !== 'progress') notFound();
  return <StudyIndex section={section} />;
}
