import { notFound } from 'next/navigation';
import { StudyIndex } from '@/components/study-index';

export default async function Page({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (section !== 'notes' && section !== 'practice' && section !== 'flashcards' && section !== 'mistakes' &&
      section !== 'tutor' && section !== 'progress' && section !== 'trash') notFound();
  return <StudyIndex section={section} />;
}
