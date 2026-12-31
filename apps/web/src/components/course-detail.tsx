'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowLeft, BookOpen, CloudUpload, Download, FileText, FolderOpen, Pencil, RotateCcw, Trash2, X } from 'lucide-react';
import { api, downloadFile, errorText, formatDate, formatSize, uploadFile, type Course, type Limits, type Material } from '@/lib/api';
import { useResource } from '@/lib/use-resource';
import { CourseModal, DeleteModal } from './course-modal';
import { Dialog } from './dialog';
import { EmptyState, ErrorState, Skeleton } from './states';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { KnowledgeWorkspace, type OpenSource } from './knowledge-workspace';
import { isProcessing, issueText, phaseLabel } from '@/lib/knowledge';

type Transfer = { id: string; file: File; progress: number; status: 'queued' | 'sending' | 'failed'; error?: string };
type Modal = 'course-edit' | 'course-delete' | { kind: 'file-edit' | 'file-delete'; file: Material };

const labels: Record<Material['status'], string> = { uploading: 'Upload interrupted', uploaded: 'Available', failed: 'Upload failed', deleting: 'Cleanup pending' };

export function CourseDetail({ courseId }: { courseId: string }) {
  const router = useRouter();
  const path = `/courses/${courseId}`;
  const course = useResource<Course>(path);
  const files = useResource<Material[]>(`${path}/files`);
  const limits = useResource<Limits>('/limits');
  const [source, setSource] = useState<OpenSource>();
  const [processing, setProcessing] = useState<string>();
  const [modal, setModal] = useState<Modal>();
  const [transfer, setTransfer] = useState<Transfer[]>([]);
  const [uploading, setUploading] = useState(false);
  const [downloading, setDownloading] = useState<string>();
  const [announcement, setAnnouncement] = useState('');
  const [actionError, setActionError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const running = useRef(false);
  const [dragging, setDragging] = useState(false);
  const active = course.data?.status === 'active';
  const close = () => setModal(undefined);
  const refresh = () => { course.refresh(); files.refresh(); };

  const processingFiles = files.data?.some((file) => isProcessing(file.processing?.phase));
  const refreshFiles = files.refresh;
  useEffect(() => {
    if (!processingFiles) return;
    const timer = window.setInterval(refreshFiles, 2000);
    return () => window.clearInterval(timer);
  }, [processingFiles, refreshFiles]);

  async function changeProcessing(id: string, cancel: boolean) {
    setProcessing(id);
    setActionError('');
    try {
      await api(`${path}/files/${id}/processing`, { method: cancel ? 'DELETE' : 'POST' });
      refreshFiles();
    } catch (error) { setActionError(errorText(error)); }
    finally { setProcessing(undefined); }
  }

  function showPreview(material: string) {
    setSource({ material });
    document.getElementById('knowledge-heading')?.scrollIntoView({ block: 'start' });
  }

  function update(id: string, values: Partial<Transfer>) {
    setTransfer((items) => items.map((item) => item.id === id ? { ...item, ...values } : item));
  }

  async function send(items: Transfer[]) {
    if (!active || !limits.data || running.current || !items.length) return;
    running.current = true;
    setUploading(true);
    setAnnouncement('');
    setActionError('');
    setTransfer((existing) => [...existing.filter((entry) => !items.some((item) => item.id === entry.id)), ...items]);
    let succeeded = 0;
    let failed = 0;
    try {
      for (const item of items) {
        const extension = item.file.name.split('.').pop()?.toLowerCase() ?? '';
        const message = !limits.data.allowed_extensions.includes(extension) ? 'This file format is unsupported.'
          : item.file.size === 0 ? 'This file is empty.'
          : item.file.size > limits.data.max_upload_bytes ? `The file exceeds ${formatSize(limits.data.max_upload_bytes)}.` : '';
        if (message) { failed++; update(item.id, { status: 'failed', error: message }); continue; }
        update(item.id, { status: 'sending', progress: 0, error: undefined });
        try {
          await uploadFile(courseId, item.id, item.file, (progress) => update(item.id, { progress }));
          succeeded++;
          setTransfer((existing) => existing.filter((entry) => entry.id !== item.id));
        } catch (error) {
          failed++;
          update(item.id, { status: 'failed', error: errorText(error) });
        }
      }
      const summary = [succeeded ? `${succeeded} ${succeeded === 1 ? 'file uploaded' : 'files uploaded'}.` : '',
        failed ? `${failed} ${failed === 1 ? 'upload needs' : 'uploads need'} attention.` : ''].filter(Boolean).join(' ');
      setAnnouncement(summary);
    } finally {
      running.current = false;
      setUploading(false);
      files.refresh();
    }
  }

  function selected(selectedFiles: FileList | null) {
    if (!selectedFiles?.length) return;
    void send(Array.from(selectedFiles, (file) => ({ id: crypto.randomUUID(), file, progress: 0, status: 'queued' })));
  }

  async function download(id: string) {
    setDownloading(id);
    setActionError('');
    try { await downloadFile(courseId, id); }
    catch (error) { setActionError(errorText(error)); }
    finally { setDownloading(undefined); }
  }

  return <>
    <Link href="/workspace/courses" className="text-link back-link"><ArrowLeft size={16} aria-hidden /> Course library</Link>
    {course.error && <ErrorState message={course.error} status={course.status} onRetry={course.refresh} />}
    {!course.data && course.loading && <Skeleton />}
    {course.data && <>
      <div className="page-title detail-title">
        <div><span className="course-icon detail-icon"><BookOpen size={23} strokeWidth={1.55} aria-hidden /></span>
          <h1>{course.data.title}</h1>{course.data.description && <p className="course-description">{course.data.description}</p>}
        </div>
        <div className="page-actions">
          {active && <Button variant="secondary" onClick={() => setModal('course-edit')}><Pencil size={16} aria-hidden /> Edit course</Button>}
          <Button variant="secondary" className="danger-text" disabled={uploading} onClick={() => setModal('course-delete')}>
            <Trash2 size={16} aria-hidden /> {active ? 'Delete course' : 'Retry course deletion'}
          </Button>
        </div>
      </div>
      {!active && <ErrorState message="Course deletion is pending. Retry deletion to finish removing its materials." />}
      <section aria-labelledby="files-heading" className="materials-section">
        <div className="section-title"><h2 id="files-heading">Materials</h2>{files.data && <span className="file-count">{files.data.length} {files.data.length === 1 ? 'file' : 'files'}</span>}</div>
        {active && <>
          {limits.error && <ErrorState message={limits.error} status={limits.status} onRetry={limits.refresh} />}
          {limits.data && <div className={dragging ? 'upload-zone dragging' : 'upload-zone'}
            onDragOver={(event) => { event.preventDefault(); if (!uploading) setDragging(true); }}
            onDragLeave={(event) => { if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
            onDrop={(event) => { event.preventDefault(); setDragging(false); selected(event.dataTransfer.files); }}>
            <span className="empty-icon"><CloudUpload size={23} strokeWidth={1.55} aria-hidden /></span>
            <div><h3>Add study materials</h3><p>PDF, PPTX, DOCX, TXT, Markdown, PNG, JPEG, WEBP · Up to {formatSize(limits.data.max_upload_bytes)} each</p></div>
            <input ref={input} data-testid="material-picker" hidden type="file" multiple accept={limits.data.allowed_extensions.map((extension) => `.${extension}`).join(',')}
              onChange={(event) => { selected(event.currentTarget.files); event.currentTarget.value = ''; }} />
            <Button variant="secondary" onClick={() => input.current?.click()} disabled={uploading}><CloudUpload size={17} aria-hidden /> Choose files</Button>
          </div>}
        </>}
        <div role="status" className={announcement ? 'upload-notice' : 'sr-only'}>{announcement}</div>
        {transfer.length > 0 && <ul className="transfer-list" aria-label="Upload progress">
          {transfer.map((item) => <li key={item.id} className="transfer-row">
            <div><strong>{item.file.name}</strong>
              {item.status === 'failed' ? <p className="danger-text" role="alert">{item.error}</p> : <>
                <p>{item.status === 'queued' ? 'Waiting to upload' : item.progress === 100 ? 'Verifying in Storage…' : `Uploading · ${item.progress}%`}</p>
                <progress aria-label={`Upload progress for ${item.file.name}`} max={100} value={item.progress} />
              </>}
            </div>
            {item.status === 'failed' && <div className="file-actions">
              <Button variant="secondary" size="small" disabled={uploading || !active} onClick={() => void send([{ ...item, progress: 0, status: 'queued' }])}>Retry upload</Button>
              <Button variant="ghost" size="icon" aria-label={`Dismiss upload message for ${item.file.name}`} onClick={() => setTransfer((entries) => entries.filter(({ id }) => id !== item.id))}><X size={17} aria-hidden /></Button>
            </div>}
          </li>)}
        </ul>}
        {actionError && <ErrorState message={actionError} />}
        {files.error && <ErrorState message={files.error} status={files.status} onRetry={files.refresh} />}
        {!files.data && files.loading && <Skeleton />}
        {files.data?.length === 0 && <EmptyState icon={FolderOpen} title="No materials yet" description="Add a lecture, reading, or assignment to start this course’s library." />}
        {!!files.data?.length && <ul className="file-list" aria-label="Course materials">
          {files.data.map((file) => <li className="file-row" key={file.id}>
            <span className="file-icon"><FileText size={21} strokeWidth={1.6} aria-hidden /></span>
            <div className="file-info"><strong>{file.display_name}</strong><span>{file.extension.toUpperCase()} · {formatSize(file.size_bytes)} · {formatDate(file.created_at)}</span></div>
            {file.status !== 'uploaded' && <span className="status-pill">{labels[file.status]}</span>}
            {active && file.status === 'uploaded' && file.processing && <div className="processing-status">
              <span className="status-pill" aria-live="polite">{phaseLabel[file.processing.phase]}</span>
              {file.processing.error_code && <small>{issueText(file.processing.error_code)}</small>}
              <div className="processing-actions">
                {file.processing.has_preview && <Button variant="secondary" size="small"
                  aria-label={`Preview ${file.display_name}`} onClick={() => showPreview(file.id)}>Preview</Button>}
                <Button variant="ghost" size="small" disabled={processing === file.id}
                  onClick={() => void changeProcessing(file.id, isProcessing(file.processing?.phase))}>
                  {isProcessing(file.processing.phase) ? 'Cancel processing'
                    : file.processing.phase === 'unprocessed' ? 'Process file'
                    : file.processing.phase === 'failed' || file.processing.phase === 'canceled' ? 'Retry processing' : 'Reprocess'}
                </Button>
              </div>
            </div>}
            <div className="file-actions">
              {active && file.status === 'uploaded' && <>
                <Button variant="ghost" size="icon" disabled={Boolean(downloading)} aria-label={`Download ${file.display_name}`} title="Download" onClick={() => void download(file.id)}><Download size={18} aria-hidden /></Button>
                <Button variant="ghost" size="icon" aria-label={`Rename ${file.display_name}`} title="Rename" onClick={() => setModal({ kind: 'file-edit', file })}><Pencil size={17} aria-hidden /></Button>
              </>}
              {active && (file.status === 'failed' || file.status === 'uploading') && !transfer.some(({ id }) => id === file.upload_id) && <RetryFile file={file} disabled={uploading} onSelect={(replacement) => {
                void send([{ id: file.upload_id, file: replacement, status: 'queued', progress: 0 }]);
              }} />}
              <Button variant="ghost" size="icon" className="danger-text" disabled={uploading} title={file.status === 'deleting' ? 'Retry deletion' : 'Delete'}
                aria-label={file.status === 'deleting' ? `Retry deletion of ${file.display_name}` : `Delete ${file.display_name}`}
                onClick={() => setModal({ kind: 'file-delete', file })}><Trash2 size={17} aria-hidden /></Button>
            </div>
          </li>)}
        </ul>}
      </section>
      {active && <KnowledgeWorkspace courseId={courseId} files={files.data} source={source} onSource={setSource} />}
      {modal === 'course-edit' && <CourseModal course={course.data} onClose={close} onSaved={() => { close(); course.refresh(); }} />}
      {modal === 'course-delete' && <DeleteModal title="Delete course?" description={`This permanently removes ${course.data.title} and all its materials.`} onClose={close} onSettled={refresh}
        action={async () => { await api(path, { method: 'DELETE' }); router.push('/workspace/courses'); }} />}
      {typeof modal === 'object' && modal.kind === 'file-delete' && <DeleteModal title="Delete material?" description={`This permanently removes ${modal.file.display_name} from this course.`} onClose={close} onSettled={files.refresh}
        action={async () => { await api(`${path}/files/${modal.file.id}`, { method: 'DELETE' }); setTransfer((items) => items.filter(({ id }) => id !== modal.file.upload_id)); }} />}
      {typeof modal === 'object' && modal.kind === 'file-edit' && <RenameFile file={modal.file} path={path} onClose={close} onSaved={() => { close(); files.refresh(); }} />}
    </>}
  </>;
}

function RetryFile({ file, disabled, onSelect }: { file: Material; disabled: boolean; onSelect: (file: File) => void }) {
  const input = useRef<HTMLInputElement>(null);
  return <>
    <input hidden ref={input} type="file" accept={`.${file.extension}`} onChange={(event) => {
      const next = event.currentTarget.files?.[0];
      if (next) onSelect(next);
      event.currentTarget.value = '';
    }} />
    <Button variant="ghost" size="icon" disabled={disabled} title="Select the original file to retry" aria-label={`Retry upload of ${file.display_name}`} onClick={() => input.current?.click()}><RotateCcw size={17} aria-hidden /></Button>
  </>;
}

function RenameFile({ file, path, onClose, onSaved }: { file: Material; path: string; onClose: () => void; onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api(`${path}/files/${file.id}`, { method: 'PATCH', body: { display_name: values.get('display_name') } });
      onSaved();
    } catch (error) { setError(errorText(error)); setBusy(false); }
  }
  return <Dialog title="Rename material" description={`Keep the .${file.extension} extension.`} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={save}>
      <label htmlFor="material-name">Filename</label><Input id="material-name" name="display_name" required maxLength={180} defaultValue={file.display_name} />
      {error && <p className="error-box" role="alert">{error}</p>}
      <div className="dialog-actions"><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save name'}</Button></div>
    </form>
  </Dialog>;
}
