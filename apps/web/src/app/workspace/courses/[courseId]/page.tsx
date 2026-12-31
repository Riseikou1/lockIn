import { notFound } from 'next/navigation';
import { CourseDetail } from '@/components/course-detail';

export const metadata = { title: 'Course materials' };

export default async function Page({ params }: { params: Promise<{ courseId: string }> }) {
  const { courseId } = await params;
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(courseId)) notFound();
  return <CourseDetail courseId={courseId} />;
}
