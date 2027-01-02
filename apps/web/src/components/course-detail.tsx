'use client';

import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowLeft, CloudUpload, Download, FileText, FolderInput, FolderOpen, FolderPlus, Pencil, RotateCcw, Trash2, X } from 'lucide-react';
import { api, downloadFile, errorText, formatDate, formatSize, uploadFile, type Course, type Limits, type Material } from '@/lib/api';
import { useResource } from '@/lib/use-resource';
import { DeleteModal } from './course-modal';
import { Dialog } from './dialog';
import { EmptyState, ErrorState, Skeleton } from './states';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { LegacyTutorHistory } from './legacy-tutor-history';
import { FolderDeleteDialog } from './folder-deletion';
import { isProcessing, issueText, phaseLabel, type Processing } from '@/lib/knowledge';
import type { AttemptSummary, GenerateFrom, Topic } from '@/lib/learning';
import { GenerateDialog, LearningJobs } from './learning/generate';
import type { PracticeItem } from './learning/practice';
import { documentHref, FolderDialog, folderHref, FolderList, MoveMaterialDialog } from './library-workspace';
import { limitation } from '@/lib/explanations';
import { useLocale } from '@/lib/locale';

const Notebook = dynamic(() => import('./learning/notebook').then((module) => module.Notebook), { loading: () => <Skeleton /> });
const Practice = dynamic(() => import('./learning/practice').then((module) => module.Practice), { loading: () => <Skeleton /> });
const Progress = dynamic(() => import('./learning/progress').then((module) => module.Progress), { loading: () => <Skeleton /> });
const Mistakes = dynamic(() => import('./learning/mistakes').then((module) => module.Mistakes), { loading: () => <Skeleton /> });
const DocumentDesk = dynamic(() => import('./document-desk').then((module) => module.DocumentDesk), { loading: () => <Skeleton /> });
const ChatWorkspace = dynamic(() => import('./chat-workspace').then((module) => module.ChatWorkspace), { loading: () => <Skeleton /> });

function warmSection(section: string) {
  if (section === 'notebook') { void import('./learning/notebook'); void import('./learning/rich-editor'); }
  if (section === 'practice') void import('./learning/practice');
  if (section === 'progress') void import('./learning/progress');
  if (section === 'mistakes') void import('./learning/mistakes');
  if (section === 'tutor') void import('./chat-workspace');
}

type Transfer = { id: string; file: File; progress: number; status: 'queued' | 'sending' | 'failed'; error?: string };
type Modal = 'course-edit' | 'course-delete' | 'subfolder' | { kind: 'file-edit' | 'file-delete' | 'move-file'; file: Material };

const courseSections = { materials: 'Materials', tutor: 'AI Chat', notebook: 'Notebook', practice: 'Practice', mistakes: 'Mistakes', progress: 'Progress' } as const;
type CourseSection = keyof typeof courseSections;

const labels = { uploading: ['Upload interrupted', '업로드 중단'], uploaded: ['Available', '사용 가능'],
  failed: ['Upload failed', '업로드 실패'], deleting: ['Cleanup pending', '삭제 대기 중'] } as const;
const koreanPhase = { unprocessed: '처리 대기 중', queued: '추출 대기 중', parsing: '내용 추출 중',
  indexing: '검색 데이터 생성 중', ready: '처리 완료', partial: '일부 처리 완료', failed: '처리 실패', canceled: '처리 취소됨' } as const;

export function CourseDetail({ courseId }: { courseId: string }) {
  const { t, language } = useLocale();
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedSection = searchParams.get('section');
  const section: CourseSection = requestedSection && Object.hasOwn(courseSections, requestedSection)
    ? requestedSection as CourseSection : 'materials';
  const resourceId = searchParams.get('item') ?? undefined;
  const resourceKind = searchParams.get('kind');
  const view = searchParams.get('view');
  const documentId = searchParams.get('document');
  const linkedPage = Number(searchParams.get('page'));
  const libraryParent = searchParams.get('folder');
  const practiceItem: PracticeItem | undefined = resourceId && (resourceKind === 'attempt' || resourceKind === 'deck')
    ? { kind: resourceKind, id: resourceId } : undefined;
  const path = `/courses/${courseId}`;
  const learning = `${path}/learning`;
  const [generation, setGeneration] = useState<GenerateFrom>();
  const topics = useResource<Topic[]>(section !== 'materials' || generation ? `${learning}/topics` : null);
  const [jobFocus, setJobFocus] = useState(0);
  const [progressVersion, setProgressVersion] = useState(0);
  const [notebookVersion, setNotebookVersion] = useState(0);
  const [learningError, setLearningError] = useState('');
  const [folderOffset, setFolderOffset] = useState(0);
  const quizRequest = useRef<{ quiz: string; id: string } | undefined>(undefined);
  const course = useResource<Course>(path);
  const files = useResource<Material[]>(`${path}/files`);
  const placed = useResource<Material[]>(section === 'materials'
    ? `/library/files?folder=${documentId && libraryParent ? libraryParent : courseId}&offset=${folderOffset}` : null);
  const folders = useResource<Course[]>('/folders');
  const document = files.data?.find((file) => file.id === documentId && file.status === 'uploaded');
  const limits = useResource<Limits>(section === 'materials' ? '/limits' : null);
  const [documentPanel, setDocumentPanel] = useState<'document' | 'chat'>('document');
  const [chatVisible, setChatVisible] = useState(true);
  const [processing, setProcessing] = useState<string>();
  const [modal, setModal] = useState<Modal>();
  const [transfer, setTransfer] = useState<Transfer[]>([]);
  const [uploading, setUploading] = useState(false);
  const [downloading, setDownloading] = useState<string>();
  const [announcement, setAnnouncement] = useState('');
  const [actionError, setActionError] = useState('');
  const [removingUploads, setRemovingUploads] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const running = useRef(false);
  const [dragging, setDragging] = useState(false);
  const active = course.data?.status === 'active';
  const close = () => setModal(undefined);
  const refresh = () => { course.refresh(); files.refresh(); placed.refresh(); folders.refresh(); };

  const refreshFiles = files.refresh;
  const refreshPlaced = placed.refresh;

  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => { refreshFiles(); refreshPlaced(); }, 2600);
    return () => window.clearInterval(timer);
  }, [processing, refreshFiles, refreshPlaced]);

  async function changeProcessing(file: Material) {
    setProcessing(file.id);
    setActionError('');
    try {
      let progress: Processing;
      do {
        progress = await api<Processing>(`/courses/${file.course_id}/files/${file.id}/processing`, { method: 'POST' });
        refreshFiles(); refreshPlaced();
      } while (progress.phase === 'queued');
      if (progress.error_code) setActionError(issueText(progress.error_code));
    } catch (error) { setActionError(errorText(error)); }
    finally { setProcessing(undefined); }
  }

  function move(next: CourseSection, id?: string, kind?: PracticeItem['kind'], retainDocument = false) {
    const query = new URLSearchParams();
    if (next !== 'materials') query.set('section', next);
    if (id) query.set('item', id);
    if (kind) query.set('kind', kind);
    if (retainDocument && documentId) query.set('document', documentId);
    if (retainDocument && libraryParent) query.set('folder', libraryParent);
    window.history.pushState(null, '', `${window.location.pathname}${query.size ? '?' + query : ''}`);
  }

  async function openArtifact(kind: 'quiz' | 'cards', id: string) {
    setLearningError('');
    topics.refresh();
    if (kind === 'cards') { move('practice', id, 'deck'); return; }
    if (quizRequest.current?.quiz !== id) quizRequest.current = { quiz: id, id: crypto.randomUUID() };
    try {
      const attempt = await api<AttemptSummary>(`${learning}/quizzes/${id}/attempts`, {
        method: 'POST', body: { request_id: quizRequest.current.id },
      });
      quizRequest.current = undefined;
      move('practice', attempt.id, 'attempt');
    } catch (cause) { setLearningError(errorText(cause)); }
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
        const message = !limits.data.allowed_extensions.includes(extension) ? t('This file format is unsupported.', '지원하지 않는 파일 형식입니다.')
          : item.file.size === 0 ? t('This file is empty.', '파일이 비어 있습니다.')
          : item.file.size > limits.data.max_upload_bytes ? t(`The file exceeds ${formatSize(limits.data.max_upload_bytes)}.`, `파일 크기가 ${formatSize(limits.data.max_upload_bytes)} 한도를 초과합니다.`) : '';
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
      const summary = [succeeded ? t(`${succeeded} ${succeeded === 1 ? 'file uploaded' : 'files uploaded'}.`, `파일 ${succeeded}개를 업로드했습니다.`) : '',
        failed ? t(`${failed} ${failed === 1 ? 'upload needs' : 'uploads need'} attention.`, `업로드 ${failed}개를 확인하세요.`) : ''].filter(Boolean).join(' ');
      setAnnouncement(summary);
    } finally {
      running.current = false;
      setUploading(false);
      files.refresh();
      placed.refresh();
    }
  }

  function selected(selectedFiles: FileList | null) {
    if (!selectedFiles?.length) return;
    void send(Array.from(selectedFiles, (file) => ({ id: crypto.randomUUID(), file, progress: 0, status: 'queued' })));
  }

  async function download(file: Material) {
    setDownloading(file.id);
    setActionError('');
    try { await downloadFile(file.course_id, file.id, file.display_name); }
    catch (error) { setActionError(errorText(error)); }
    finally { setDownloading(undefined); }
  }

  async function discardUpload(uploadId: string, folder = courseId) {
    setRemovingUploads((items) => [...items, uploadId]);
    setActionError('');
    try {
      await api(`/courses/${folder}/files/uploads/${uploadId}`, { method: 'DELETE' });
      setTransfer((items) => items.filter(({ id }) => id !== uploadId));
      setAnnouncement('');
    } catch (cause) { setActionError(errorText(cause)); }
    finally {
      setRemovingUploads((items) => items.filter((id) => id !== uploadId));
      files.refresh(); placed.refresh();
    }
  }

  return <>
    <Link href={documentId ? folderHref(libraryParent && folders.data?.some(({ id }) => id === libraryParent) ? libraryParent : courseId) :
      course.data?.parent_id ? folderHref(course.data.parent_id) : '/workspace/courses'} className="text-link back-link">
      <ArrowLeft size={16} aria-hidden /> {documentId ? t('Back to folder', '폴더로 돌아가기') : t('My Library', '내 자료실')}
    </Link>
    {course.error && <ErrorState message={course.error} status={course.status} onRetry={course.refresh} requestId={course.requestId} />}
    {!course.data && course.loading && <Skeleton />}
    {course.data && <>
      {!documentId && <div className="page-title detail-title">
        <div>
          <h1>{course.data.title}</h1>
          {course.data.description && <p className="course-description">{course.data.description}</p>}
        </div>
        <div className="page-actions">
          {active && <Button onClick={() => setModal('subfolder')}><FolderPlus size={16} aria-hidden /> {t('Create subfolder', '하위 폴더 만들기')}</Button>}
          {active && <Button variant="secondary" onClick={() => setModal('course-edit')}><Pencil size={16} aria-hidden /> {t('Edit folder', '폴더 편집')}</Button>}
          <Button variant="secondary" className="danger-text" disabled={uploading} onClick={() => setModal('course-delete')}>
            <Trash2 size={16} aria-hidden /> {active ? t('Delete folder', '폴더 삭제') : t('Retry deletion', '삭제 재시도')}
          </Button>
        </div>
      </div>}
      {!active && <ErrorState message={t('Folder deletion is pending. Retry deletion to finish removing its materials.', '폴더 삭제가 진행 중입니다. 파일을 제거하려면 삭제를 다시 시도하세요.')} />}
      {active && <>
        <nav className="course-sections" aria-label={t('Course workspace', '폴더 학습 공간')}>
          {(Object.entries(courseSections) as [CourseSection, string][]).map(([key, label]) => <button type="button" key={key}
            onPointerEnter={() => warmSection(key)} onFocus={() => warmSection(key)}
            aria-current={section === key ? 'page' : undefined} onClick={() => move(key, undefined, undefined, key === 'materials' || key === 'tutor')}>
            {key === 'materials' && documentId ? t('Document', '문서') : t(label, { materials: '자료', tutor: 'AI 채팅', notebook: '노트', practice: '연습', mistakes: '오답', progress: '학습 진도' }[key])}
          </button>)}
        </nav>
        <LearningJobs base={learning} courseId={courseId} stamp={files.data?.map((file) => `${file.id}:${file.processing?.updated_at}`).join('|')}
          focus={jobFocus} onArtifact={(kind, id) => void openArtifact(kind, id)}
          onNote={(id) => { setNotebookVersion((value) => value + 1); move('notebook', id); }}
          onTopics={() => { topics.refresh(); setProgressVersion((value) => value + 1); move('progress'); }} />
        {learningError && <ErrorState message={learningError} />}
      </>}
      {active && section === 'materials' && documentId && (document ?
        <>
          <div className="document-mobile-tabs" role="group" aria-label={t('Document panels', '문서 패널')}>
            <Button size="small" variant={documentPanel === 'document' ? 'primary' : 'secondary'} onClick={() => setDocumentPanel('document')}>{t('Document', '문서')}</Button>
            <Button size="small" variant={documentPanel === 'chat' ? 'primary' : 'secondary'} onClick={() => { setChatVisible(true); setDocumentPanel('chat'); }}>{t('AI Chat', 'AI 채팅')}</Button>
          </div>
          <div className={`document-workbench ${chatVisible ? '' : 'document-chat-collapsed'} show-${documentPanel}`}>
            <aside className="document-navigation"><h2>{t('Documents', '문서')}</h2>
              {(placed.data ?? files.data ?? []).filter((item) => item.status === 'uploaded').map((item) =>
                <Link aria-current={item.id === document.id ? 'page' : undefined} key={item.id} href={documentHref(item)}><FileText size={15} aria-hidden />{item.display_name}</Link>)}
            </aside>
            <div className="document-center">
              {actionError && <ErrorState message={actionError} />}
              <div className="document-chat-toggle"><Button size="small" variant="secondary" onClick={() => setChatVisible((value) => !value)}>
                {chatVisible ? t('Hide chat', '채팅 숨기기') : t('Show chat', '채팅 보기')}</Button></div>
              <DocumentDesk key={document.id} file={document} page={Number.isInteger(linkedPage) && linkedPage > 0 ? linkedPage : undefined} processing={processing === document.id}
                onProcess={() => void changeProcessing(document)} onGenerate={(kind) => setGeneration({ kind, source: document.id })} />
            </div>
            {chatVisible && <div className="document-chat"><ChatWorkspace key={document.id}
              context={{ scope: 'document', targetId: document.id, title: document.display_name }} /></div>}
          </div>
        </>
        : files.loading ? <Skeleton /> : <ErrorState message={files.error ?? t('This document could not be found.', '문서를 찾을 수 없습니다.')} />)}
      {(!active || section === 'materials' && !documentId) && <section aria-labelledby="files-heading" className="materials-section">
        {!!folders.data?.some((folder) => folder.parent_id === courseId) && <section>
          <div className="section-title"><h2>{t('Subfolders', '하위 폴더')}</h2></div>
          <FolderList folders={folders.data.filter((folder) => folder.parent_id === courseId)} all={folders.data} />
        </section>}
        <div className="section-title"><h2 id="files-heading">{t('Materials', '자료')}</h2></div>
        {active && <>
          {limits.error && <ErrorState message={limits.error} status={limits.status} onRetry={limits.refresh} />}
          {limits.data && <div className={dragging ? 'upload-zone dragging' : 'upload-zone'}
            onDragOver={(event) => { event.preventDefault(); if (!uploading) setDragging(true); }}
            onDragLeave={(event) => { if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
            onDrop={(event) => { event.preventDefault(); setDragging(false); selected(event.dataTransfer.files); }}>
            <span className="empty-icon"><CloudUpload size={23} strokeWidth={1.55} aria-hidden /></span>
            <div><h3>{t('Upload materials', '자료 업로드')}</h3><p>PDF, PPTX, DOCX, TXT, Markdown, PNG, JPEG, WEBP · {t('Max', '최대')} {formatSize(limits.data.max_upload_bytes)}</p></div>
            <input ref={input} data-testid="material-picker" hidden type="file" multiple accept={limits.data.allowed_extensions.map((extension) => `.${extension}`).join(',')}
              onChange={(event) => { selected(event.currentTarget.files); event.currentTarget.value = ''; }} />
            <Button variant="secondary" onClick={() => input.current?.click()} disabled={uploading}><CloudUpload size={17} aria-hidden /> {t('Choose files', '파일 선택')}</Button>
          </div>}
        </>}
        <div role="status" className={announcement ? 'upload-notice' : 'sr-only'}>{announcement}</div>
        {transfer.length > 0 && <ul className="transfer-list" aria-label={t('Upload progress', '업로드 진행률')}>
          {transfer.map((item) => <li key={item.id} className="transfer-row">
            <div><strong>{item.file.name}</strong>
              {item.status === 'failed' ? <p className="danger-text" role="alert">{item.error}</p> : <>
                <p>{item.status === 'queued' ? t('Waiting to upload', '업로드 대기 중') : item.progress === 100 ? t('Verifying in Storage…', '저장소 확인 중…') : t(`Uploading · ${item.progress}%`, `업로드 중 · ${item.progress}%`)}</p>
                <progress aria-label={`Upload progress for ${item.file.name}`} max={100} value={item.progress} />
              </>}
            </div>
            {item.status === 'failed' && <div className="file-actions">
              <Button variant="secondary" size="small" disabled={uploading || !active || removingUploads.includes(item.id)} onClick={() => void send([{ ...item, progress: 0, status: 'queued' }])}>{t('Retry upload', '업로드 재시도')}</Button>
              <Button variant="ghost" size="icon" disabled={removingUploads.includes(item.id)}
                aria-label={t(`Remove failed upload ${item.file.name}`, `실패한 업로드 ${item.file.name} 제거`)}
                onClick={() => void discardUpload(item.id)}><X size={17} aria-hidden /></Button>
            </div>}
          </li>)}
        </ul>}
        {actionError && <ErrorState message={actionError} />}
        {active && placed.error && <ErrorState message={placed.error} status={placed.status} onRetry={placed.refresh} requestId={placed.requestId} />}
        {active && !placed.data && placed.loading && <Skeleton />}
        {(active ? placed.data : files.data)?.length === 0 && <EmptyState icon={FolderOpen} title={t('No materials yet', '자료가 없습니다')} description={t('Upload a document to start studying.', '문서를 업로드하여 학습을 시작하세요.')} />}
        {!!(active ? placed.data : files.data)?.length && <ul className="file-list" aria-label={t('Course materials', '폴더 자료')}>
          {(active ? placed.data : files.data)?.filter((file) => file.status === 'uploaded' || !transfer.some(({ id }) => id === file.upload_id))
            .map((file) => <li className="file-row" key={file.id}>
            <span className="file-icon"><FileText size={21} strokeWidth={1.6} aria-hidden /></span>
            <div className="file-info">{file.status === 'uploaded' ?
              <Link className="text-link" href={documentHref(file)}>{file.display_name}</Link> : <strong>{file.display_name}</strong>}
              <span>{file.extension.toUpperCase()} · {formatSize(file.size_bytes)} · {formatDate(file.created_at)}</span></div>
            {file.status !== 'uploaded' && <span className="status-pill">{t(labels[file.status][0], labels[file.status][1])}</span>}
            {active && file.status === 'uploaded' && file.processing && <div className="processing-status">
              <span className="status-pill" aria-live="polite">{t(phaseLabel[file.processing.phase], koreanPhase[file.processing.phase])}</span>
              {file.processing.error_code && <small>{language === 'ko' ? limitation(file.processing.error_code, t) : issueText(file.processing.error_code)}</small>}
              <div className="processing-actions">
                {file.processing.has_preview && <Button variant="secondary" size="small" asChild>
                  <Link href={documentHref(file)} aria-label={t(`Preview ${file.display_name}`, `${file.display_name} 미리 보기`)}>{t('Open', '열기')}</Link></Button>}
                {!file.processing.has_preview && <Button variant="ghost" size="small" disabled={!!processing}
                  onClick={() => void changeProcessing(file)}>
                  {isProcessing(file.processing.phase) && file.processing.completed_units > 0 ? t('Resume extraction', '텍스트 추출 계속')
                    : file.processing.phase === 'failed' ? t('Retry extraction', '추출 재시도') : t('Process file', '파일 처리')}
                </Button>}
                {!!file.processing.total_units && !file.processing.has_preview &&
                  <small>{file.processing.completed_units}/{file.processing.total_units}</small>}
                {file.processing.has_preview && file.course_id === courseId && <details className="material-study-actions">
                  <summary>{t('Study actions', '학습 작업')}</summary>
                  <div className="learning-actions">
                    <Button variant="ghost" size="small" onClick={() => setGeneration({ kind: 'notes', source: file.id })}>{t('Generate notes', '노트 생성')}</Button>
                    <Button variant="ghost" size="small" onClick={() => setGeneration({ kind: 'quiz', source: file.id })}>{t('Generate quiz', '퀴즈 생성')}</Button>
                    <Button variant="ghost" size="small" onClick={() => setGeneration({ kind: 'cards', source: file.id })}>{t('Generate flashcards', '플래시카드 생성')}</Button>
                  </div>
                </details>}
              </div>
            </div>}
            <div className="file-actions">
              {active && file.status === 'uploaded' && <>
                <Button variant="ghost" size="icon" disabled={Boolean(downloading)} aria-label={t(`Download ${file.display_name}`, `${file.display_name} 다운로드`)} title={t('Download', '다운로드')} onClick={() => void download(file)}><Download size={18} aria-hidden /></Button>
                <Button variant="ghost" size="icon" aria-label={t(`Move ${file.display_name}`, `${file.display_name} 이동`)} title={t('Move file', '파일 이동')} onClick={() => setModal({ kind: 'move-file', file })}><FolderInput size={17} aria-hidden /></Button>
                <Button variant="ghost" size="icon" aria-label={t(`Rename ${file.display_name}`, `${file.display_name} 이름 변경`)} title={t('Rename', '이름 변경')} onClick={() => setModal({ kind: 'file-edit', file })}><Pencil size={17} aria-hidden /></Button>
              </>}
              {active && (file.status === 'failed' || file.status === 'uploading') && !transfer.some(({ id }) => id === file.upload_id) && <RetryFile file={file} disabled={uploading} onSelect={(replacement) => {
                void send([{ id: file.upload_id, file: replacement, status: 'queued', progress: 0 }]);
              }} />}
              <Button variant="ghost" size="icon" className="danger-text" disabled={uploading || removingUploads.includes(file.upload_id)} title={file.status === 'deleting' ? 'Retry deletion' : 'Delete'}
                aria-label={file.status === 'deleting' ? t(`Retry deletion of ${file.display_name}`, `${file.display_name} 삭제 재시도`) : t(`Delete ${file.display_name}`, `${file.display_name} 삭제`)}
                onClick={() => file.status === 'failed' || file.status === 'uploading'
                  ? void discardUpload(file.upload_id, file.course_id) : setModal({ kind: 'file-delete', file })}><Trash2 size={17} aria-hidden /></Button>
            </div>
          </li>)}
        </ul>}
        {active && (folderOffset > 0 || placed.data?.length === 100) && <div className="page-actions">
          {folderOffset > 0 && <Button variant="secondary" size="small" onClick={() => setFolderOffset((value) => value - 100)}>{t('Previous files', '이전 파일')}</Button>}
          {placed.data?.length === 100 && <Button variant="secondary" size="small" onClick={() => setFolderOffset((value) => value + 100)}>{t('Next files', '다음 파일')}</Button>}
        </div>}
      </section>}
      {active && section === 'tutor' && (!documentId || document) && <>
        <ChatWorkspace key={documentId ?? courseId} context={document
          ? { scope: 'document', targetId: document.id, title: document.display_name }
          : { scope: 'folder', targetId: courseId, title: course.data.title }} />
        <LegacyTutorHistory course={courseId} />
      </>}
      {active && section === 'notebook' && <Notebook key={notebookVersion} base={learning} courseId={courseId} selected={resourceId} files={files.data ?? []}
        onSelect={(id) => move('notebook', id)} onGenerate={() => setGeneration({ kind: 'notes' })} />}
      {active && section === 'practice' && <Practice base={learning} courseId={courseId} topics={topics.data ?? []}
        initial={view === 'cards' ? 'cards' : 'quiz'} showMistakes={view === 'mistakes'}
        open={practiceItem} onOpen={(item) => move('practice', item?.id, item?.kind)} onGenerate={(kind) => setGeneration({ kind })} />}
      {active && section === 'progress' && <Progress key={progressVersion} base={learning} courseId={courseId}
        topics={topics.data ?? []} files={files.data ?? []} onChange={topics.refresh} onGenerate={setGeneration}
        onAttempt={(id) => move('practice', id, 'attempt')} />}
      {active && section === 'mistakes' && <Mistakes courseId={courseId} />}
      {active && generation && <GenerateDialog base={learning} files={files.data ?? []} topics={topics.data ?? []}
        from={generation} onClose={() => setGeneration(undefined)} onJob={() => {
          setGeneration(undefined); setJobFocus((value) => value + 1);
        }} />}
      {modal === 'course-edit' && <FolderDialog folders={folders.data ?? []} folder={course.data} onClose={close} onSaved={() => { close(); refresh(); }} />}
      {modal === 'subfolder' && <FolderDialog folders={folders.data ?? []} parent={courseId} onClose={close}
        onSaved={(folder) => { close(); router.push(folderHref(folder.id)); }} />}
      {modal === 'course-delete' && <FolderDeleteDialog course={courseId} onClose={close}
        onFinished={() => router.push('/workspace/courses')} />}
      {typeof modal === 'object' && modal.kind === 'file-delete' && <DeleteModal
        title={t('Permanently delete this file?', '파일을 영구 삭제할까요?')}
        description={t(`Permanently remove ${modal.file.display_name} and its extracted content and explanations. Existing notes and conversations are kept.`,
          `${modal.file.display_name} 파일과 추출된 내용 및 설명을 영구 삭제합니다. 기존 노트와 대화는 유지됩니다.`)} onClose={close} onSettled={refresh}
        action={async () => { await api(`/courses/${modal.file.course_id}/files/${modal.file.id}`, { method: 'DELETE' }); setTransfer((items) => items.filter(({ id }) => id !== modal.file.upload_id)); }} />}
      {typeof modal === 'object' && modal.kind === 'file-edit' && <RenameFile file={modal.file} path={`/courses/${modal.file.course_id}`} onClose={close} onSaved={() => { close(); refresh(); }} />}
      {typeof modal === 'object' && modal.kind === 'move-file' && <MoveMaterialDialog file={modal.file} folders={folders.data ?? []}
        onClose={close} onSaved={() => { close(); refresh(); }} />}
    </>}
  </>;
}

function RetryFile({ file, disabled, onSelect }: { file: Material; disabled: boolean; onSelect: (file: File) => void }) {
  const { t } = useLocale();
  const input = useRef<HTMLInputElement>(null);
  return <>
    <input hidden ref={input} type="file" accept={`.${file.extension}`} onChange={(event) => {
      const next = event.currentTarget.files?.[0];
      if (next) onSelect(next);
      event.currentTarget.value = '';
    }} />
    <Button variant="ghost" size="icon" disabled={disabled} title={t('Select the original file to retry', '재시도할 원본 파일 선택')} aria-label={t(`Retry upload of ${file.display_name}`, `${file.display_name} 업로드 재시도`)} onClick={() => input.current?.click()}><RotateCcw size={17} aria-hidden /></Button>
  </>;
}

function RenameFile({ file, path, onClose, onSaved }: { file: Material; path: string; onClose: () => void; onSaved: () => void }) {
  const { t } = useLocale();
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
  return <Dialog title={t('Rename material', '파일 이름 변경')} description={t(`Keep the .${file.extension} extension.`, `.${file.extension} 확장자를 유지하세요.`)} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={save}>
      <label htmlFor="material-name">{t('Filename', '파일 이름')}</label><Input id="material-name" name="display_name" required maxLength={180} defaultValue={file.display_name} />
      {error && <p className="error-box" role="alert">{error}</p>}
      <div className="dialog-actions"><Button variant="secondary" onClick={onClose} disabled={busy}>{t('Cancel', '취소')}</Button>
        <Button type="submit" disabled={busy}>{busy ? t('Saving…', '저장 중…') : t('Save name', '이름 저장')}</Button></div>
    </form>
  </Dialog>;
}
