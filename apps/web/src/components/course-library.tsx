'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useDeferredValue, useState } from 'react';
import { ArrowRight, BookOpen, FolderOpen, Plus, Search } from 'lucide-react';
import { formatDate, type Course } from '@/lib/api';
import { useResource } from '@/lib/use-resource';
import { CourseModal } from './course-modal';
import { EmptyState, ErrorState, Skeleton } from './states';
import { Button } from './ui/button';
import { Input } from './ui/input';

export function CourseLibrary({ overview = false }: { overview?: boolean }) {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('recent');
  const [creating, setCreating] = useState(false);
  const query = useDeferredValue(search.trim());
  const resource = useResource<Course[]>(`/courses?${new URLSearchParams({ q: query, sort })}`);
  const courses = overview ? resource.data?.slice(0, 3) : resource.data;
  const newCourse = <Button onClick={() => setCreating(true)}><Plus size={17} aria-hidden /> New course</Button>;

  return <>
    {overview ? <>
      <div className="page-title"><div><h1>Study overview</h1><p>Pick up where you left off with your courses.</p></div>{newCourse}</div>
      <section className="overview-banner" aria-label="Course library">
        <div className="banner-grid" aria-hidden />
        <div className="banner-content">
          <span className="banner-icon"><BookOpen size={22} strokeWidth={1.5} aria-hidden /></span>
          <h2>Your study shelf.</h2>
          <p>Keep the materials for each class together, ready for the next study session.</p>
          <Link href="/workspace/courses" className="banner-link">Browse course library <ArrowRight size={16} aria-hidden /></Link>
        </div>
      </section>
      <div className="section-title"><h2>Recent courses</h2><Link href="/workspace/courses" className="text-link">All courses <ArrowRight size={15} aria-hidden /></Link></div>
    </> : <>
      <div className="page-title"><div><h1>Course library</h1><p>Find and organize your course workspaces.</p></div>{newCourse}</div>
      <div className="library-toolbar">
        <label className="search-box"><Search size={18} aria-hidden /><Input aria-label="Search courses" type="search" placeholder="Search courses…" maxLength={120} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
        <select className="field sort-field" aria-label="Sort courses" value={sort} onChange={(event) => setSort(event.target.value)}>
          <option value="recent">Recently updated</option><option value="title">Title A–Z</option><option value="oldest">Oldest first</option>
        </select>
      </div>
    </>}
    {resource.error && <ErrorState message={resource.error} status={resource.status} onRetry={resource.refresh} />}
    {!courses && resource.loading && <Skeleton />}
    {courses?.length === 0 && <EmptyState icon={FolderOpen} title={query ? 'No matching courses' : 'No courses yet'}
      description={query ? 'Try a different search term.' : 'Create a course to start saving its study materials.'}>
      {query ? <Button variant="secondary" onClick={() => setSearch('')}>Clear search</Button> : null}
    </EmptyState>}
    {!!courses?.length && <ul className="course-grid" aria-label={overview ? 'Recent courses' : 'Course workspaces'}>
      {courses.map((course) => <li key={course.id}>
        <Link className="course-card" href={`/workspace/courses/${course.id}`}>
          <div className="course-card-top"><span className="course-icon"><BookOpen size={20} strokeWidth={1.6} aria-hidden /></span><ArrowRight size={17} aria-hidden /></div>
          <h3>{course.title}</h3>{course.description && <p>{course.description}</p>}
          <span className={course.status === 'deleting' ? 'status-pill' : 'course-date'}>
            {course.status === 'deleting' ? 'Cleanup pending' : `Updated ${formatDate(course.updated_at)}`}
          </span>
        </Link>
      </li>)}
    </ul>}
    {creating && <CourseModal onClose={() => setCreating(false)} onSaved={(course) => {
      setCreating(false);
      router.push(`/workspace/courses/${course.id}`);
    }} />}
  </>;
}
