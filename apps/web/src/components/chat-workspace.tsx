'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowUp, BookOpen, Check, Copy, FileText, Folder, MessageSquare, Paperclip, Pencil, Plus, RotateCcw, Sparkles, Square, Trash2, X } from 'lucide-react';
import Markdown from 'react-markdown';
import rehypeHighlight from 'rehype-highlight';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import { api, apiStream, errorText, uploadFile, type Course, type Material } from '@/lib/api';
import type { Connections, Model, Provider, Scope, Thread, Turn } from '@/lib/chat';
import { useLocale } from '@/lib/locale';
import { useResource } from '@/lib/use-resource';
import { locationText, type Processing } from '@/lib/knowledge';
import { Dialog } from './dialog';
import { ErrorState } from './states';
import { Button } from './ui/button';
import { Input } from './ui/input';

const prompts = [
  ['Explain a difficult concept', '어려운 개념 설명해 줘', 'Explain a difficult concept step by step.', '어려운 개념을 단계별로 설명해 줘.'],
  ['Find the key ideas', '핵심 개념 찾기', 'What are the key ideas I should understand?', '꼭 이해해야 할 핵심 개념이 뭐야?'],
  ['Help me prepare for an exam', '시험 준비하기', 'Help me make a plan to prepare for my exam.', '시험 준비 계획을 세우는 데 도움을 줘.'],
] as const;

type Context = { scope: Scope; targetId?: string; title?: string };
type Run = { thread: string; turn: string; controller: AbortController; folder: boolean };
type AskOverrides = Pick<Turn, 'question' | 'attachments' | 'allow_vision' | 'provider' | 'model'>;

export function ChatWorkspace({ context, initialThread }: { context?: Context; initialThread?: string }) {
  const { t, output } = useLocale();
  const threads = useResource<Thread[]>('/chat');
  const folders = useResource<Course[]>('/folders');
  const files = useResource<Material[]>('/library/files');
  const connections = useResource<Connections>('/ai/connections');
  const [selected, setSelected] = useState(initialThread ?? '');
  const [scope, setScope] = useState<Scope>(context?.scope ?? 'general');
  const [target, setTarget] = useState(context?.targetId ?? '');
  const [question, setQuestion] = useState('');
  const [provider, setProvider] = useState<Provider>();
  const [model, setModel] = useState('');
  const [documentConsent, setDocumentConsent] = useState(false);
  const [vision, setVision] = useState(false);
  const [attachments, setAttachments] = useState<string[]>([]);
  const [uploadFolder, setUploadFolder] = useState('');
  const [attachOpen, setAttachOpen] = useState(false);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [live, setLive] = useState<Turn>();
  const [copied, setCopied] = useState('');
  const [dialog, setDialog] = useState<'rename' | 'delete'>();
  const run = useRef<Run | null>(null);
  const messagePane = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const upload = useRef<HTMLInputElement>(null);
  const thread = threads.data?.find((item) => item.id === selected);
  const history = useResource<Turn[]>(selected ? `/chat/${selected}/turns` : null);
  const list = (threads.data ?? []).filter((item) => !context || item.scope === context.scope && item.target_id === context.targetId);
  const currentScope = thread?.scope ?? scope;
  const currentTarget = thread?.target_id ?? target;
  const managed = connections.data?.managed;
  const usingPro = connections.data?.access_mode === 'pro' && managed?.active;
  const connected = usingPro ? [{ provider: 'openai' as const, model: managed.model, status: 'connected' as const }]
    : connections.data?.connections.filter((item) => item.status === 'connected') ?? [];
  const activeProvider = usingPro ? 'openai' : provider ?? connections.data?.default_provider ?? undefined;
  const connection = connected.find((item) => item.provider === activeProvider);
  const available = useResource<{ models: Model[] }>(connection && !usingPro ? `/ai/connections/${activeProvider}/models` : null);
  const catalogs = usingPro ? [{ id: 'openai' as const, name: 'OpenAI · Pro', models: [{ id: managed.model, name: managed.model, vision: managed.vision ?? true }] }]
    : connections.data?.catalog.map((item) => {
    if (item.id !== activeProvider || !available.data) return item;
    const models = available.data.models;
    const saved = item.models.filter((choice) => choice.id === connection?.model && !models.some((entry) => entry.id === choice.id));
    return { ...item, models: [...saved, ...models] };
  });
  const catalog = catalogs?.find((item) => item.id === activeProvider);
  const actualModel = usingPro ? managed.model : model || connection?.model || '';
  const canSeeImages = !!catalog?.models.find((item) => item.id === actualModel)?.vision;
  const needsConsent = currentScope !== 'general' || attachments.length > 0;
  const allTurns = history.data ?? [];
  const visible = live ? [...allTurns.filter((item) => item.id !== live.id), live] : allTurns;
  const blocked = running || uploading || available.loading || !connection || (needsConsent && !documentConsent)
    || (currentScope !== 'general' && !currentTarget);

  useEffect(() => () => { run.current?.controller.abort(); }, []);
  useEffect(() => {
    if (running && messagePane.current) messagePane.current.scrollTop = messagePane.current.scrollHeight;
  }, [live, running]);

  function selectThread(id: string) {
    if (!context) {
      const url = new URL(window.location.href);
      if (id) url.searchParams.set('thread', id); else url.searchParams.delete('thread');
      window.history.replaceState(null, '', url);
    }
    setSelected(id); setLive(undefined); setError(''); setDocumentConsent(false);
    setVision(false); setAttachments([]); setQuestion('');
  }

  async function execute(text: string, folder = false, resume?: Turn, override?: AskOverrides) {
    if (running || !connection && !resume || !text.trim() || ((needsConsent || resume?.attachments.length ||
      override?.attachments.length) && !documentConsent)) return;
    setRunning(true); setError(''); setLive(undefined);
    const controller = new AbortController();
    let id = selected;
    const turnId = resume?.id ?? crypto.randomUUID();
    run.current = { thread: id, turn: turnId, controller, folder };
    let latest: Turn | undefined;
    const receive = (event: Record<string, unknown>) => {
      if (event.type === 'start' || event.type === 'turn') {
        latest = event.turn as Turn;
        setLive(latest);
      }
      if (event.type === 'delta' && latest) {
        latest = { ...latest, answer: latest.answer + String(event.text) };
        setLive(latest);
      }
    };
    try {
      if (!id) {
        const created = await api<Thread>('/chat', { method: 'POST', signal: controller.signal, body: {
          scope: currentScope, target_id: currentScope === 'general' ? null : currentTarget,
          title: t('New conversation', '새 대화'),
        } });
        id = created.id; setSelected(id);
        if (!context) {
          const url = new URL(window.location.href);
          url.searchParams.set('thread', id);
          window.history.replaceState(null, '', url);
        }
      }
      run.current = { thread: id, turn: turnId, controller, folder };
      if (!resume) {
        setQuestion('');
        const body = {
          request_id: turnId, question: text, provider: override?.provider ?? activeProvider,
          model: override?.model ?? actualModel, language: output,
          attachments: override?.attachments ?? attachments, vision: override?.allow_vision ?? (vision && canSeeImages),
          consent: documentConsent, summarize_folder: folder,
        };
        await apiStream(`/chat/${id}/turns`, body, controller.signal, receive);
        setAttachments([]);
      }
      if (resume || folder || latest?.resumable) {
        if (run.current) run.current.folder = true;
        do {
          const continuing = latest;
          await apiStream(`/chat/${id}/turns/${turnId}/continue`, { consent: documentConsent }, controller.signal, receive);
          if (latest === continuing) break;
        } while (latest?.resumable && !controller.signal.aborted);
      }
      threads.refresh();
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorText(cause));
    } finally {
      run.current = null;
      setRunning(false);
      history.refresh();
    }
  }

  async function stop() {
    const active = run.current;
    if (!active) return;
    active.controller.abort();
    if (!active.thread) return;
    try {
      const next = await api<Turn>(`/chat/${active.thread}/turns/${active.turn}${active.folder ? '/pause' : ''}`, { method: 'DELETE' });
      setLive(next); history.refresh();
    } catch (cause) { setError(errorText(cause)); }
  }

  async function uploadAttachment(file: File) {
    const destination = uploadFolder || (currentScope === 'folder' ? currentTarget : '');
    if (!destination) return;
    setUploading(true); setError('');
    const uploadId = crypto.randomUUID();
    try {
      const material = await uploadFile(destination, uploadId, file, () => undefined);
      let state: Processing;
      do {
        state = await api<Processing>(`/courses/${material.course_id}/files/${material.id}/processing`, { method: 'POST' });
      } while (state.phase === 'queued');
      if (state.phase === 'failed') setError(t('The file was uploaded, but text extraction failed.', '파일을 업로드했지만 텍스트를 추출하지 못했습니다.'));
      setAttachments((items) => [...items, material.id].slice(0, 4));
      files.refresh();
    } catch (cause) { setError(errorText(cause)); } finally { setUploading(false); }
  }

  async function editThread(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      if (dialog === 'rename') {
        await api(`/chat/${selected}`, { method: 'PATCH', body: { title: new FormData(event.currentTarget).get('title') } });
      } else {
        await api(`/chat/${selected}`, { method: 'DELETE' });
        selectThread('');
      }
      setDialog(undefined); threads.refresh();
    } catch (cause) { setError(errorText(cause)); setDialog(undefined); }
  }

  const textLabels = {
    covered: t('Covered', '완료'), partial: t('Partially covered', '일부 완료'),
    unavailable: t('Unavailable', '사용할 수 없음'), pending: t('Pending', '대기 중'),
  };
  const previewFiles = files.data?.filter((file) => file.status === 'uploaded') ?? [];
  const attach = (id: string) => setAttachments((items) => items.includes(id) ? items.filter((item) => item !== id) : [...items, id].slice(0, 4));

  return <div className={context ? 'chat-workspace chat-embedded' : 'chat-workspace'}>
    <aside className="chat-history" aria-label={t('Conversation history', '대화 기록')}>
      <Button variant="secondary" onClick={() => selectThread('')} disabled={running}><Plus size={16} aria-hidden /> {t('New conversation', '새 대화')}</Button>
      <div className="chat-history-list">
        {list.map((item) => <button key={item.id} disabled={running} aria-current={selected === item.id}
          onClick={() => selectThread(item.id)}><MessageSquare size={15} aria-hidden /><span>{item.title}</span></button>)}
      </div>
    </aside>
    <section className="chat-main" aria-label={t('AI Chat', 'AI 채팅')}>
      <header className="chat-header">
        <div><h1>{context ? t('AI Chat', 'AI 채팅') : thread?.title ?? t('AI Chat', 'AI 채팅')}</h1>
          <p>{context?.title ?? (currentScope === 'folder' ? folders.data?.find((item) => item.id === currentTarget)?.title :
            currentScope === 'document' ? previewFiles.find((item) => item.id === currentTarget)?.display_name :
              t('General conversation', '일반 대화'))}</p></div>
        {selected && <div className="chat-header-actions">
          <Button variant="ghost" size="icon" aria-label={t('Rename conversation', '대화 이름 변경')} disabled={running}
            onClick={() => setDialog('rename')}><Pencil size={16} aria-hidden /></Button>
          <Button variant="ghost" size="icon" aria-label={t('Delete conversation', '대화 삭제')} disabled={running}
            onClick={() => setDialog('delete')}><Trash2 size={16} aria-hidden /></Button>
        </div>}
      </header>
      <div className="chat-messages" ref={messagePane}>
        {!visible.length && <div className="chat-empty">
          <span className="chat-symbol"><Sparkles size={25} aria-hidden /></span>
          <h2>{t('What are you studying?', '어떤 내용을 공부하고 있나요?')}</h2>
          <p>{t('Ask a question or choose study materials to give your conversation context.',
            '궁금한 점을 물어보거나 대화에 사용할 학습 자료를 선택하세요.')}</p>
          <div className="chat-starters">{prompts.map(([en, ko, enPrompt, koPrompt]) =>
            <button type="button" key={en} onClick={() => { setQuestion(t(enPrompt, koPrompt)); input.current?.focus(); }}>
              <BookOpen size={15} aria-hidden /> {t(en, ko)}
            </button>)}</div>
        </div>}
        {visible.map((turn) => <article className="chat-turn" key={turn.id}>
          <p className="chat-question">{turn.question}</p>
          <div className="chat-answer">
            <div className="chat-answer-meta"><Sparkles size={15} aria-hidden /> {turn.model}</div>
            {turn.answer && <div className="chat-markdown"><Markdown remarkPlugins={[remarkGfm, remarkMath]}
              rehypePlugins={[[rehypeKatex, { trust: false, maxExpand: 100, maxSize: 20 }], rehypeHighlight]} skipHtml
              components={{ img: () => null, a: ({ children }) => <span>{children}</span> }}>
              {turn.answer}
            </Markdown></div>}
            {turn.status === 'pending' && !turn.answer && <p className="knowledge-muted">
              {running ? t('Working…', '처리 중…') : t('You can continue this request.', '이 요청을 이어서 진행할 수 있습니다.')}</p>}
            {turn.status === 'canceled' && <p className="knowledge-muted">{t('Generation stopped.', '생성을 중지했습니다.')}</p>}
            {turn.status === 'failed' && <p className="knowledge-muted">{turn.error_code === 'source_removed' ?
              t('A source was deleted.', '참고 자료가 삭제되었습니다.') :
              t('The response could not be completed.', '응답을 완료하지 못했습니다.')}</p>}
            {!!turn.sources.length && <div className="chat-sources" aria-label={t('Sources', '참고 자료')}>
              {turn.sources.map((source) => <Link key={source.label}
                href={`/workspace/courses/${source.course_id}?document=${source.material_id}${source.locator.kind === 'page' ? `&page=${source.locator.start}` : ''}`}>
                <FileText size={15} aria-hidden /> [{source.label}] {source.filename} · {locationText(source.locator)}
              </Link>)}
            </div>}
            {!!turn.coverage.length && <details className="chat-coverage" open={turn.status !== 'complete'}>
              <summary>{t('File coverage', '파일 처리 현황')} ({turn.coverage.filter((item) => item.status !== 'pending').length}/{turn.coverage.length})</summary>
              <ul>{turn.coverage.map((item) => <li key={item.id}><span>{item.name}</span> <small>{textLabels[item.status]}</small></li>)}</ul>
            </details>}
            <div className="chat-message-actions">
              {!!turn.answer && <Button variant="ghost" size="small" onClick={() => {
                void navigator.clipboard.writeText(turn.answer).then(() => setCopied(turn.id), () => setError(t('Could not copy the response.', '응답을 복사하지 못했습니다.')));
              }}>{copied === turn.id ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />}
                {copied === turn.id ? t('Copied', '복사됨') : t('Copy', '복사')}</Button>}
              {turn.status === 'pending' && !running ?
                <Button variant="secondary" size="small" disabled={blocked} onClick={() => void execute(turn.question, turn.resumable, turn)}>
                  {t('Resume', '이어서 진행')}</Button> :
                <Button variant="ghost" size="small" disabled={blocked} onClick={() => void execute(turn.question, !!turn.coverage.length, undefined, turn)}>
                  <RotateCcw size={15} aria-hidden /> {t('Regenerate', '다시 생성')}</Button>}
            </div>
          </div>
        </article>)}
      </div>
      <div className="chat-bottom">
        {error && <ErrorState message={error} />}
        {(connections.error || history.error) && <ErrorState message={connections.error || history.error || ''} />}
        {!connection && connections.data && <div className="chat-connect">
          <span>{t('Connect an AI provider to send messages.', '메시지를 보내려면 AI 제공자를 연결하세요.')}</span>
          <Link className="text-link" href="/workspace/settings">{t('Open AI settings', 'AI 설정 열기')}</Link>
        </div>}
        <form className="chat-composer" onSubmit={(event) => { event.preventDefault(); void execute(question); }}>
          {!context && !selected && <div className="chat-selectors">
            <label><span className="sr-only">{t('Conversation scope', '대화 범위')}</span>
              <select className="field" value={scope} onChange={(event) => {
                setScope(event.target.value as Scope); setTarget(''); setDocumentConsent(false);
              }}><option value="general">{t('General chat', '일반 채팅')}</option><option value="document">{t('Document', '문서')}</option>
                <option value="folder">{t('Folder', '폴더')}</option></select>
            </label>
            {scope !== 'general' && <select className="field" aria-label={t('Select study materials', '학습 자료 선택')}
              value={target} onChange={(event) => { setTarget(event.target.value); setDocumentConsent(false); }}>
              <option value="">{t('Select study materials', '학습 자료 선택')}</option>
              {(scope === 'folder' ? folders.data?.map((item) => [item.id, item.title]) :
                previewFiles.map((item) => [item.id, item.display_name]))?.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>}
          </div>}
          <textarea ref={input} value={question} maxLength={6000} rows={2} onChange={(event) => setQuestion(event.target.value)}
            aria-label={t('Message', '메시지')} placeholder={t('Ask a study question…', '학습 질문을 입력하세요…')} />
          {!!attachments.length && <div className="chat-attachments">{attachments.map((id) =>
            <button type="button" key={id} onClick={() => attach(id)} title={t('Remove attachment', '첨부 자료 제거')}>
              {previewFiles.find((item) => item.id === id)?.display_name ?? t('Attached file', '첨부 파일')} <X size={13} aria-hidden />
            </button>)}</div>}
          <div className="chat-composer-actions">
            <Button variant="ghost" size="icon" onClick={() => setAttachOpen(true)} disabled={running || uploading}
              aria-label={t('Attach study materials', '학습 자료 첨부')}><Paperclip size={18} aria-hidden /></Button>
            {!!connected.length && <select className="field" aria-label={t('Provider and model', '제공자 및 모델')}
              value={connection ? `${activeProvider}/${actualModel}` : ''} disabled={running}
              onChange={(event) => {
                const [next, nextModel] = event.target.value.split('/');
                setProvider(next as Provider); setModel(nextModel); setDocumentConsent(false); setVision(false);
              }}>
              {!connection && <option value="" disabled>{t('Select provider', '제공자 선택')}</option>}
              {catalogs?.filter((item) => connected.some((saved) => saved.provider === item.id)).flatMap((item) =>
                item.models.map((choice) => <option key={choice.id} value={`${item.id}/${choice.id}`}>{item.name} · {choice.name}</option>))}
            </select>}
            <div className="chat-send">
              {running ? <Button size="icon" variant="secondary" onClick={() => void stop()}
                aria-label={t('Stop generation', '생성 중지')}><Square size={16} aria-hidden /></Button> :
                <Button size="icon" type="submit" disabled={blocked || !question.trim()}
                  aria-label={t('Send message', '메시지 보내기')}><ArrowUp size={20} aria-hidden /></Button>}
            </div>
          </div>
        </form>
        {needsConsent && <div className="chat-consent">
          <label><input type="checkbox" checked={documentConsent} disabled={running} onChange={(event) => setDocumentConsent(event.target.checked)} />
            {t(`Share selected study content with ${catalog?.name ?? 'the selected provider'}`,
              `${catalog?.name ?? '선택한 제공자'}에 선택한 학습 자료 공유`)}</label>
          {canSeeImages && <label><input type="checkbox" checked={vision} disabled={running} onChange={(event) => setVision(event.target.checked)} />
            {t('Include images or a requested PDF page', '이미지 또는 요청한 PDF 페이지 포함')}</label>}
        </div>}
        {currentScope === 'folder' && <Button variant="ghost" size="small" disabled={blocked || attachments.length > 0}
          onClick={() => void execute(question || t('Summarize the entire folder into a study guide.', '폴더 전체를 학습 가이드로 요약해 줘.'), true)}>
          <Folder size={16} aria-hidden /> {t('Summarize entire folder', '폴더 전체 요약')}</Button>}
      </div>
    </section>
    {attachOpen && <Dialog title={t('Attach study materials', '학습 자료 첨부')} onClose={() => setAttachOpen(false)}>
      <p>{t('Select up to four files from your library, or upload a file.', '자료실에서 최대 네 개를 선택하거나 파일을 업로드하세요.')}</p>
      <div className="attach-library">{previewFiles.map((item) => <label key={item.id}>
        <input type="checkbox" checked={attachments.includes(item.id)} disabled={attachments.length >= 4 && !attachments.includes(item.id)}
          onChange={() => { attach(item.id); setDocumentConsent(false); }} /> {item.display_name}</label>)}</div>
      <label>{t('Upload to folder', '업로드할 폴더')}<select className="field" value={uploadFolder || (currentScope === 'folder' ? currentTarget : '')}
        onChange={(event) => setUploadFolder(event.target.value)}><option value="">{t('Choose folder', '폴더 선택')}</option>
        {folders.data?.map((folder) => <option value={folder.id} key={folder.id}>{folder.title}</option>)}
      </select></label>
      <input ref={upload} type="file" hidden accept=".pdf,.docx,.pptx,.txt,.md,.jpg,.jpeg,.png,.webp"
        onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadAttachment(file); }} />
      <div className="dialog-actions">
        <Button variant="secondary" disabled={uploading || attachments.length >= 4 || !(uploadFolder || currentScope === 'folder' && currentTarget)}
          onClick={() => upload.current?.click()}>{uploading ? t('Uploading and extracting…', '업로드 및 텍스트 추출 중…') : t('Upload file', '파일 업로드')}</Button>
        <Button onClick={() => setAttachOpen(false)}>{t('Done', '완료')}</Button>
      </div>
    </Dialog>}
    {dialog && <Dialog title={dialog === 'rename' ? t('Rename conversation', '대화 이름 변경') : t('Delete conversation?', '대화를 삭제할까요?')}
      onClose={() => setDialog(undefined)}>
      <form onSubmit={(event) => void editThread(event)}>
        {dialog === 'rename' ? <Input name="title" aria-label={t('Conversation name', '대화 이름')} defaultValue={thread?.title}
          minLength={1} maxLength={100} required /> : <p>{t('All messages in this conversation will be deleted.', '이 대화의 모든 메시지가 삭제됩니다.')}</p>}
        <div className="dialog-actions"><Button variant="secondary" onClick={() => setDialog(undefined)}>{t('Cancel', '취소')}</Button>
          <Button type="submit" variant={dialog === 'delete' ? 'danger' : 'primary'}>
            {dialog === 'rename' ? t('Save name', '이름 저장') : t('Delete conversation', '대화 삭제')}</Button></div>
      </form>
    </Dialog>}
  </div>;
}
