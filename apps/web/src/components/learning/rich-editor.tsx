'use client';

import { useLocale } from '@/lib/locale';

import { useState } from 'react';
import { EditorContent, useEditor, useEditorState, type Editor, type JSONContent } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { Highlight } from '@tiptap/extension-highlight';
import { Mathematics } from '@tiptap/extension-mathematics';
import { TableKit } from '@tiptap/extension-table';
import { TaskItem } from '@tiptap/extension-task-item';
import { TaskList } from '@tiptap/extension-task-list';
import { Bold, Code, Highlighter, Italic, List, ListChecks, ListOrdered, Quote, Redo2, Table, Undo2 } from 'lucide-react';
import 'katex/dist/katex.min.css';

import { Button } from '../ui/button';
import { Dialog } from '../dialog';
import { Input } from '../ui/input';

interface Equation { block: boolean; latex: string; pos?: number }

export function RichEditor({ initial, onChange, label }: {
  initial: JSONContent; onChange: (document: JSONContent) => void; label?: string;
}) {
  const { t } = useLocale();
  const [equation, setEquation] = useState<Equation>();
  const editor = useEditor({
    immediatelyRender: false,
    extensions: [
      StarterKit.configure({ link: false }),
      Highlight,
      TaskList,
      TaskItem.configure({ nested: true }),
      TableKit.configure({ table: { resizable: false, renderWrapper: true } }),
      Mathematics.configure({
        inlineOptions: { onClick: (node, pos) => setEquation({ block: false, latex: node.attrs.latex, pos }) },
        blockOptions: { onClick: (node, pos) => setEquation({ block: true, latex: node.attrs.latex, pos }) },
        katexOptions: { trust: false, strict: 'error', maxExpand: 100, maxSize: 20, throwOnError: false },
      }),
    ],
    content: initial,
    editorProps: {
      attributes: { role: 'textbox', 'aria-label': label ?? t('Note content', '노트 내용'), 'aria-multiline': 'true', class: 'note-content' },
    },
    onUpdate: ({ editor }) => onChange(editor.getJSON()),
  });
  return <>
    <div className="rich-editor">
      {editor && <EditorToolbar editor={editor} onMath={(block) => setEquation({ latex: '', block })} />}
      <EditorContent editor={editor} />
    </div>
    {editor && equation && <Dialog title={equation.block ? t('Block equation', '블록 수식') : t('Inline equation', '인라인 수식')} onClose={() => setEquation(undefined)}>
      <form className="editor-form" onSubmit={(event) => {
        event.preventDefault();
        const { block, pos, latex } = equation;
        const chain = editor.chain().focus();
        if (!latex.trim()) return;
        if (block) {
          if (pos === undefined) chain.insertBlockMath({ latex }).run();
          else chain.updateBlockMath({ latex, pos }).run();
        } else if (pos === undefined) chain.insertInlineMath({ latex }).run();
        else chain.updateInlineMath({ latex, pos }).run();
        setEquation(undefined);
      }}>
        <label htmlFor="note-latex">LaTeX</label>
        <Input id="note-latex" required value={equation.latex} maxLength={1000}
          onChange={(event) => setEquation({ ...equation, latex: event.currentTarget.value })} />
        <div className="dialog-actions"><Button type="submit">{t('Save equation', '수식 저장')}</Button></div>
      </form>
    </Dialog>}
  </>;
}

function EditorToolbar({ editor, onMath }: { editor: Editor; onMath: (block: boolean) => void }) {
  const { t } = useLocale();
  const active = useEditorState({
    editor,
    selector: ({ editor }) => ({
      bold: editor.isActive('bold'), italic: editor.isActive('italic'), highlight: editor.isActive('highlight'),
      bulletList: editor.isActive('bulletList'), orderedList: editor.isActive('orderedList'), taskList: editor.isActive('taskList'),
      blockquote: editor.isActive('blockquote'), codeBlock: editor.isActive('codeBlock'),
      table: editor.isActive('table'), undo: editor.can().undo(), redo: editor.can().redo(),
      heading: editor.isActive('heading', { level: 1 }) ? '1' : editor.isActive('heading', { level: 2 }) ? '2'
        : editor.isActive('heading', { level: 3 }) ? '3' : '0',
    }),
  });
  const commands = [
    { name: t('Bold', '굵게'), icon: Bold, pressed: active.bold, run: () => editor.chain().focus().toggleBold().run() },
    { name: t('Italic', '기울임꼴'), icon: Italic, pressed: active.italic, run: () => editor.chain().focus().toggleItalic().run() },
    { name: t('Highlight', '강조'), icon: Highlighter, pressed: active.highlight, run: () => editor.chain().focus().toggleHighlight().run() },
    { name: 'Bulleted list', icon: List, pressed: active.bulletList, run: () => editor.chain().focus().toggleBulletList().run() },
    { name: t('Numbered list', '번호 목록'), icon: ListOrdered, pressed: active.orderedList, run: () => editor.chain().focus().toggleOrderedList().run() },
    { name: 'Checklist', icon: ListChecks, pressed: active.taskList, run: () => editor.chain().focus().toggleTaskList().run() },
    { name: t('Blockquote', '인용'), icon: Quote, pressed: active.blockquote, run: () => editor.chain().focus().toggleBlockquote().run() },
    { name: t('Code block', '코드 블록'), icon: Code, pressed: active.codeBlock, run: () => editor.chain().focus().toggleCodeBlock().run() },
    { name: t('Insert table', '표 삽입'), icon: Table, run: () => editor.chain().focus().insertTable({ rows: 3, cols: 3 }).run() },
    { name: t('Undo', '실행 취소'), icon: Undo2, disabled: !active.undo, run: () => editor.chain().focus().undo().run() },
    { name: t('Redo', '다시 실행'), icon: Redo2, disabled: !active.redo, run: () => editor.chain().focus().redo().run() },
  ];
  return <div className="editor-toolbar" role="group" aria-label={t('Note formatting', '노트 서식')}>
    <select className="knowledge-select" aria-label={t('Paragraph style', '문단 서식')} value={active.heading} onChange={(event) => {
      const value = Number(event.currentTarget.value);
      if (value === 1 || value === 2 || value === 3) editor.chain().focus().setHeading({ level: value }).run();
      else editor.chain().focus().setParagraph().run();
    }}>
      <option value="0">{t('Paragraph', '문단')}</option><option value="1">{t('Heading 1', '제목 1')}</option><option value="2">{t('Heading 2', '제목 2')}</option><option value="3">{t('Heading 3', '제목 3')}</option>
    </select>
    {commands.map(({ name, icon: Icon, pressed, disabled, run }) => <Button key={name} size="icon" variant="ghost"
      aria-label={name} title={name} aria-pressed={pressed} disabled={disabled}
      onMouseDown={(event) => event.preventDefault()} onClick={run}><Icon size={17} aria-hidden /></Button>)}
    <Button size="small" variant="ghost" onClick={() => onMath(false)}>{t('Inline math', '인라인 수식')}</Button>
    <Button size="small" variant="ghost" onClick={() => onMath(true)}>{t('Block math', '블록 수식')}</Button>
    {active.table && <>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().addRowAfter().run()}>{t('Add row', '행 추가')}</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().addColumnAfter().run()}>{t('Add column', '열 추가')}</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteRow().run()}>{t('Delete row', '행 삭제')}</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteColumn().run()}>{t('Delete column', '열 삭제')}</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteTable().run()}>{t('Delete table', '표 삭제')}</Button>
    </>}
  </div>;
}
