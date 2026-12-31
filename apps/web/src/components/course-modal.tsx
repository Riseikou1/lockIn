'use client';

import { useState, type FormEvent } from 'react';
import { api, errorText, type Course } from '@/lib/api';
import { Dialog } from './dialog';
import { Button } from './ui/button';
import { Input, Textarea } from './ui/input';

export function CourseModal({ course, onClose, onSaved }: { course?: Course; onClose: () => void; onSaved: (course: Course) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const title = String(data.get('title')).trim();
    if (!title) { setError('Enter a course title.'); return; }
    setBusy(true);
    setError('');
    try {
      const saved = await api<Course>(course ? `/courses/${course.id}` : '/courses', {
        method: course ? 'PATCH' : 'POST', body: { title, description: String(data.get('description')).trim() },
      });
      onSaved(saved);
    } catch (error) {
      setError(errorText(error));
      setBusy(false);
    }
  }
  return <Dialog title={course ? 'Edit course' : 'New course'} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={save}>
      <label htmlFor="course-title">Course title</label>
      <Input id="course-title" name="title" maxLength={100} required defaultValue={course?.title} placeholder="e.g. Introduction to Sociology" />
      <label htmlFor="course-description">Description <small>Optional</small></label>
      <Textarea id="course-description" name="description" rows={3} maxLength={1000} defaultValue={course?.description} />
      {error && <p className="error-box" role="alert">{error}</p>}
      <div className="dialog-actions">
        <Button variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={busy}>{busy ? 'Saving…' : course ? 'Save course' : 'Create course'}</Button>
      </div>
    </form>
  </Dialog>;
}

export function DeleteModal({ title, description, action, onClose, onSettled }: {
  title: string; description: string; action: () => Promise<void>; onClose: () => void; onSettled?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function confirm() {
    setBusy(true);
    setError('');
    try {
      await action();
      onClose();
    } catch (error) { setError(errorText(error)); }
    finally { setBusy(false); onSettled?.(); }
  }
  return <Dialog title={title} description={description} onClose={onClose} busy={busy}>
    {error && <p className="error-box" role="alert">{error}</p>}
    <div className="dialog-actions">
      <Button variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
      <Button variant="danger" disabled={busy} onClick={() => void confirm()}>{busy ? 'Deleting…' : error ? 'Retry deletion' : 'Confirm deletion'}</Button>
    </div>
  </Dialog>;
}
