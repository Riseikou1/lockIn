'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useDeferredValue, useRef, useState, type FormEvent } from 'react';
import { ArrowRight, ChevronRight, CloudUpload, FileText, Folder, FolderPlus, Search, MessageSquare } from 'lucide-react';
import { api, errorText, formatSize, uploadFile, type Course, type Limits, type Material } from '@/lib/api';
import { useLocale } from '@/lib/locale';
import type { Thread } from '@/lib/chat';
import { PendingDeletions } from './folder-deletion';
import { useResource } from '@/lib/use-resource';
import { Dialog } from './dialog';
import { EmptyState, ErrorState, Skeleton } from './states';
import { Button } from './ui/button';
import { Input, Textarea } from './ui/input';

const library = '/workspace/courses';
export const folderHref = (id: string) => `${library}/${id}`;
export const documentHref = (file: Material) =>
  `${folderHref(file.course_id)}?document=${file.id}${file.library_folder_id ? `&folder=${file.library_folder_id}` : ''}`;

function folderName(folder: Course, folders: Course[]): string {
  const parts = [folder.title];
  let parent = folder.parent_id;
  while (parent) {
    const match = folders.find((item) => item.id === parent);
    if (!match) break;
    parts.unshift(match.title);
    parent = match.parent_id;
  }
  return parts.join(' / ');
}

export function FolderDialog({ folders, folder, parent, onClose, onSaved }: {
  folders: Course[]; folder?: Course; parent?: string; onClose: () => void; onSaved: (folder: Course) => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      onSaved(await api<Course>(folder ? `/folders/${folder.id}` : '/folders', {
        method: folder ? 'PUT' : 'POST',
        body: { title: data.get('title'), description: data.get('description'), parent_id: data.get('parent') || null },
      }));
    } catch (cause) { setError(errorText(cause)); setBusy(false); }
  }
  return <Dialog title={folder ? t('Edit folder', '폴더 편집') : t('Create folder', '폴더 만들기')} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={save}>
      <label htmlFor="folder-title">{t('Folder name', '폴더 이름')}</label>
      <Input id="folder-title" name="title" required maxLength={100} defaultValue={folder?.title} />
      <label htmlFor="folder-parent">{t('Location', '저장 위치')}</label>
      <select className="field" id="folder-parent" name="parent" defaultValue={folder?.parent_id ?? parent ?? ''}>
        <option value="">{t('My Library', '내 자료실')}</option>
        {folders.filter(({ id }) => id !== folder?.id).map((item) => <option key={item.id} value={item.id}>{folderName(item, folders)}</option>)}
      </select>
      <label htmlFor="folder-description">{t('Description', '설명')}</label>
      <Textarea id="folder-description" name="description" rows={2} maxLength={1000} defaultValue={folder?.description} />
      {error && <ErrorState message={error} />}
      <div className="dialog-actions">
        <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel', '취소')}</Button>
        <Button type="submit" disabled={busy}>{folder ? t('Save folder', '폴더 저장') : t('Create folder', '폴더 만들기')}</Button>
      </div>
    </form>
  </Dialog>;
}

export function MoveMaterialDialog({ file, folders, onClose, onSaved }: {
  file: Material; folders: Course[]; onClose: () => void; onSaved: () => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function move(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api(`/library/files/${file.id}/folder`, { method: 'PUT', body: { folder_id: new FormData(event.currentTarget).get('folder') } });
      onSaved();
    } catch (cause) { setError(errorText(cause)); setBusy(false); }
  }
  return <Dialog title={t('Move file', '파일 이동')} description={file.display_name} onClose={onClose} busy={busy}>
    <form className="editor-form" onSubmit={move}>
      <label htmlFor="destination">{t('Destination folder', '이동할 폴더')}</label>
      <select className="field" id="destination" name="folder" required defaultValue="">
        <option value="" disabled>{t('Choose a folder', '폴더 선택')}</option>
        {folders.filter(({ id }) => id !== (file.library_folder_id ?? file.course_id)).map((item) =>
          <option key={item.id} value={item.id}>{folderName(item, folders)}</option>)}
      </select>
      {error && <ErrorState message={error} />}
      <div className="dialog-actions">
        <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel', '취소')}</Button>
        <Button type="submit" disabled={busy}>{t('Move file', '파일 이동')}</Button>
      </div>
    </form>
  </Dialog>;
}

type Transfer = { file: File; id: string; progress: number; done?: boolean; error?: string };

function HomeUpload({ folders, files, onClose }: { folders: Course[]; files: File[]; onClose: () => void }) {
  const router = useRouter();
  const { t } = useLocale();
  const [entries, setEntries] = useState<Transfer[]>(() => files.map((file) => ({ file, id: crypto.randomUUID(), progress: 0 })));
  const [destination, setDestination] = useState(folders[0]?.id ?? '');
  const [resolved, setResolved] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    const title = String(new FormData(event.currentTarget).get('title') ?? '');
    const update = (id: string, patch: Partial<Transfer>) => setEntries((items) =>
      items.map((item) => item.id === id ? { ...item, ...patch } : item));
    try {
      const target = resolved || destination || (await api<Course>('/folders', { method: 'POST', body: { title } })).id;
      setResolved(target);
      let failed = false;
      for (const item of entries.filter(({ done }) => !done)) {
        update(item.id, { progress: 0, error: undefined });
        try {
          await uploadFile(target, item.id, item.file, (progress) => update(item.id, { progress }));
          update(item.id, { done: true, progress: 100 });
        } catch (cause) { failed = true; update(item.id, { error: errorText(cause) }); }
      }
      if (!failed) { onClose(); router.push(folderHref(target)); }
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }
  return <Dialog title={t('Upload study materials', '학습 자료 업로드')} busy={busy} onClose={onClose}>
    <form className="editor-form" onSubmit={upload}>
      <label htmlFor="upload-destination">{t('Upload to', '업로드 위치')}</label>
      <select className="field" id="upload-destination" value={destination} disabled={busy || !!resolved}
        onChange={(event) => setDestination(event.target.value)}>
        <option value="">{t('Create a folder', '새 폴더 만들기')}</option>
        {folders.map((folder) => <option key={folder.id} value={folder.id}>{folderName(folder, folders)}</option>)}
      </select>
      {!destination && !resolved && <><label htmlFor="upload-folder">{t('New folder name', '새 폴더 이름')}</label>
        <Input id="upload-folder" name="title" required maxLength={100} disabled={busy} /></>}
      <ul className="home-transfer-list">
        {entries.map(({ id, file, progress, done, error }) => <li key={id}>
          <strong>{file.name}</strong><span>{formatSize(file.size)}</span>
          {busy && !done && !error && <progress value={progress} max={100} aria-label={file.name} />}
          {done && <span>{t('Uploaded', '완료')}</span>}{error && <p className="danger-text" role="alert">{error}</p>}
          {error && resolved && <Button type="button" variant="ghost" size="small" disabled={busy}
            aria-label={t(`Remove failed upload ${file.name}`, `실패한 업로드 ${file.name} 제거`)} onClick={() => void (async () => {
              setBusy(true); setError('');
              try {
                await api(`/courses/${resolved}/files/uploads/${id}`, { method: 'DELETE' });
                setEntries((items) => items.filter((item) => item.id !== id));
              } catch (cause) { setError(errorText(cause)); }
              finally { setBusy(false); }
            })()}>{t('Remove', '제거')}</Button>}
        </li>)}
      </ul>
      {error && <ErrorState message={error} />}
      <div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={onClose}>{t('Close', '닫기')}</Button>
        <Button type="submit" disabled={busy}>{resolved ? t('Retry uploads', '업로드 재시도') : t('Upload files', '파일 업로드')}</Button></div>
    </form>
  </Dialog>;
}

type Activity = { kind: 'note' | 'deck' | 'attempt'; id: string; folder_id: string; title: string };

export function StudyActivity({ kind }: { kind?: Activity['kind'] }) {
  const { t } = useLocale();
  const resource = useResource<Activity[]>(`/library/activity${kind ? `?kind=${kind}` : ''}`);
  return <ResourceState resource={resource}>
    {resource.data?.length === 0 && <p className="quiet-state">{t('Study activity will appear here as you work.', '학습을 시작하면 기록이 여기에 표시됩니다.')}</p>}
    {!!resource.data?.length && <ul className="workspace-list">
      {resource.data.map((item) => {
        const query = new URLSearchParams({ section: item.kind === 'note' ? 'notebook' : 'practice', item: item.id, kind: item.kind });
        return <li key={item.id}><Link href={`${folderHref(item.folder_id)}?${query}`} prefetch>
          <span className="file-icon"><FileText size={19} aria-hidden /></span>
          <span><strong>{item.title}</strong><small>{item.kind === 'note' ? t('Note', '노트') :
            item.kind === 'deck' ? t('Flashcard deck', '플래시카드 모음') : t('Quiz attempt', '퀴즈 기록')}</small></span>
          <ChevronRight size={17} aria-hidden />
        </Link></li>;
      })}
    </ul>}
  </ResourceState>;
}

function ResourceState({ resource, children }: {
  resource: { loading: boolean; error?: string; status?: number; requestId?: string; data?: unknown; refresh: () => void };
  children: React.ReactNode;
}) {
  return <>
    {resource.error && <ErrorState message={resource.error} status={resource.status} onRetry={resource.refresh} requestId={resource.requestId} />}
    {!resource.data && resource.loading && <Skeleton lines={2} />}
    {children}
  </>;
}

export function WorkspaceLibrary({ home = false }: { home?: boolean }) {
  const { t } = useLocale();
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [upload, setUpload] = useState<File[]>();
  const [dragging, setDragging] = useState(false);
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('recent');
  const [offset, setOffset] = useState(0);
  const query = useDeferredValue(search.trim());
  const input = useRef<HTMLInputElement>(null);
  const folders = useResource<Course[]>('/folders');
  const conversations = useResource<Thread[]>(home ? '/chat' : null);
  const files = useResource<Material[]>(home ? '/library/files?recent=true' : `/library/files?${new URLSearchParams({ q: query, offset: String(offset) })}`);
  const limits = useResource<Limits>('/limits');
  const ordered = folders.data?.filter((folder) => query ? folder.title.toLowerCase().includes(query.toLowerCase()) :
    folder.parent_id === null).sort((a, b) => sort === 'title' ? a.title.localeCompare(b.title) : b.updated_at.localeCompare(a.updated_at));
  const visible = home ? ordered?.slice(0, 6) : ordered;
  const orderedFiles = sort === 'title' ? files.data?.toSorted((a, b) => a.display_name.localeCompare(b.display_name)) : files.data;

  function queue(next: FileList | null) {
    if (next?.length && folders.data) setUpload(Array.from(next));
  }
  return <>
    <div className="page-title document-home-title">
      <div><h1>{home ? t('Study workspace', '학습 공간') : t('My Library', '내 자료실')}</h1></div>
      <div className="page-actions">
        {home && <Button variant="secondary" asChild><Link href="/workspace/chat"><MessageSquare size={17} aria-hidden /> {t('Start AI chat', 'AI 채팅 시작')}</Link></Button>}
        <Button onClick={() => setCreating(true)} disabled={!folders.data}><FolderPlus size={17} aria-hidden /> {t('Create folder', '폴더 만들기')}</Button>
      </div>
    </div>
    {home && <section className={dragging ? 'upload-zone home-dropzone dragging' : 'upload-zone home-dropzone'}
      onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
      onDragLeave={(event) => { if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
      onDrop={(event) => { event.preventDefault(); setDragging(false); queue(event.dataTransfer.files); }}>
      <span className="empty-icon"><CloudUpload size={26} aria-hidden /></span>
      <div><h2>{t('Upload study materials', '학습 자료 업로드')}</h2>
        <p>{t('Drop PDFs, slides, documents, or images here.', 'PDF, 슬라이드, 문서 또는 이미지를 여기에 놓으세요.')}</p></div>
      <input type="file" multiple hidden ref={input} accept={limits.data?.allowed_extensions.map((value) => `.${value}`).join(',')}
        onChange={(event) => { queue(event.currentTarget.files); event.currentTarget.value = ''; }} />
      <Button variant="secondary" disabled={!folders.data || !limits.data} onClick={() => input.current?.click()}>{t('Choose files', '파일 선택')}</Button>
    </section>}
    {!home && <div className="library-toolbar">
      <label className="search-box"><Search size={18} aria-hidden />
        <Input type="search" maxLength={120} aria-label={t('Search library', '자료실 검색')} placeholder={t('Search folders and files…', '폴더 및 파일 검색…')}
          value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} />
      </label>
      <select className="field sort-field" value={sort} aria-label={t('Sort library', '자료 정렬')} onChange={(event) => setSort(event.target.value)}>
        <option value="recent">{t('Recently updated', '최근 수정순')}</option><option value="title">{t('Name', '이름순')}</option>
      </select>
    </div>}
    <div className={home ? 'workspace-home-columns' : 'workspace-library-columns'}>
      <section>
        <div className="section-title"><h2>{home ? t('Recent documents', '최근 문서') : t('Documents', '문서')}</h2>
          {home && <Link className="text-link" href={library}>{t('My Library', '내 자료실')} <ArrowRight size={16} aria-hidden /></Link>}</div>
        <ResourceState resource={files}>
          {!orderedFiles?.length && files.data && <p className="quiet-state">{t('No documents found.', '문서가 없습니다.')}</p>}
          {!!orderedFiles?.length && <ul className="workspace-list">{orderedFiles.map((file) => {
            const folder = folders.data?.find((item) => item.id === (file.library_folder_id ?? file.course_id));
            return <li key={file.id}><Link href={file.status === 'uploaded' ? documentHref(file) : folderHref(folder?.id ?? file.course_id)}>
              <span className="file-icon"><FileText size={19} aria-hidden /></span><span>
                <strong>{file.display_name}</strong><small>{[folder?.title, file.extension.toUpperCase(), formatSize(file.size_bytes)].filter(Boolean).join(' · ')}</small>
              </span><ChevronRight size={17} aria-hidden />
            </Link></li>;
          })}</ul>}
          {!home && <div className="page-actions">
            {offset > 0 && <Button variant="secondary" size="small" onClick={() => setOffset((value) => value - 100)}>{t('Previous', '이전')}</Button>}
            {files.data?.length === 100 && <Button variant="secondary" size="small" onClick={() => setOffset((value) => value + 100)}>{t('Next', '다음')}</Button>}
          </div>}
        </ResourceState>
      </section>
      <section>
        <div className="section-title"><h2>{t('Folders', '폴더')}</h2></div>
        <ResourceState resource={folders}>
          {visible?.length === 0 && <EmptyState icon={Folder} title={t('No folders found', '폴더가 없습니다')}
            description={query ? t('Try a different search term.', '다른 검색어를 입력하세요.') : t('Create a folder to organize your study materials.', '폴더를 만들어 학습 자료를 정리하세요.')} />}
          {!!visible?.length && <FolderList folders={visible} all={folders.data ?? []} />}
        </ResourceState>
      </section>
    </div>
    {!home && <PendingDeletions changed={() => { folders.refresh(); files.refresh(); }} />}
    {home && !!conversations.data?.length && <section className="home-activity">
      <div className="section-title"><h2>{t('Recent conversations', '최근 대화')}</h2></div>
      <ul className="workspace-list">{conversations.data.slice(0, 4).map((item) => <li key={item.id}>
        <Link href={`/workspace/chat?thread=${item.id}`}><span className="file-icon"><MessageSquare size={17} aria-hidden /></span>
          <strong>{item.title}</strong><ChevronRight size={17} aria-hidden /></Link></li>)}</ul>
    </section>}
    {home && <section className="home-activity"><div className="section-title"><h2>{t('Continue studying', '이어서 학습하기')}</h2></div><StudyActivity /></section>}
    {creating && <FolderDialog folders={folders.data ?? []} onClose={() => setCreating(false)}
      onSaved={(folder) => { setCreating(false); router.push(folderHref(folder.id)); }} />}
    {upload && <HomeUpload files={upload} folders={folders.data ?? []} onClose={() => setUpload(undefined)} />}
  </>;
}

export function FolderList({ folders, all }: { folders: Course[]; all: Course[] }) {
  return <ul className="workspace-list">{folders.map((folder) => <li key={folder.id}>
    <Link href={folderHref(folder.id)}>
      <span className="file-icon folder-list-icon"><Folder size={19} aria-hidden /></span>
      <span><strong>{folder.title}</strong>{folder.parent_id && <small>{folderName(folder, all)}</small>}</span>
      <ChevronRight size={17} aria-hidden />
    </Link>
  </li>)}</ul>;
}
