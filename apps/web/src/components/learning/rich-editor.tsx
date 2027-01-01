'use client';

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

export function RichEditor({ initial, onChange, label = 'Note content' }: {
  initial: JSONContent; onChange: (document: JSONContent) => void; label?: string;
}) {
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
      attributes: { role: 'textbox', 'aria-label': label, 'aria-multiline': 'true', class: 'note-content' },
    },
    onUpdate: ({ editor }) => onChange(editor.getJSON()),
  });
  return <>
    <div className="rich-editor">
      {editor && <EditorToolbar editor={editor} onMath={(block) => setEquation({ latex: '', block })} />}
      <EditorContent editor={editor} />
    </div>
    {editor && equation && <Dialog title={equation.block ? 'Block equation' : 'Inline equation'} onClose={() => setEquation(undefined)}>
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
        <div className="dialog-actions"><Button type="submit">Save equation</Button></div>
      </form>
    </Dialog>}
  </>;
}

function EditorToolbar({ editor, onMath }: { editor: Editor; onMath: (block: boolean) => void }) {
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
    { name: 'Bold', icon: Bold, pressed: active.bold, run: () => editor.chain().focus().toggleBold().run() },
    { name: 'Italic', icon: Italic, pressed: active.italic, run: () => editor.chain().focus().toggleItalic().run() },
    { name: 'Highlight', icon: Highlighter, pressed: active.highlight, run: () => editor.chain().focus().toggleHighlight().run() },
    { name: 'Bulleted list', icon: List, pressed: active.bulletList, run: () => editor.chain().focus().toggleBulletList().run() },
    { name: 'Numbered list', icon: ListOrdered, pressed: active.orderedList, run: () => editor.chain().focus().toggleOrderedList().run() },
    { name: 'Checklist', icon: ListChecks, pressed: active.taskList, run: () => editor.chain().focus().toggleTaskList().run() },
    { name: 'Blockquote', icon: Quote, pressed: active.blockquote, run: () => editor.chain().focus().toggleBlockquote().run() },
    { name: 'Code block', icon: Code, pressed: active.codeBlock, run: () => editor.chain().focus().toggleCodeBlock().run() },
    { name: 'Insert table', icon: Table, run: () => editor.chain().focus().insertTable({ rows: 3, cols: 3 }).run() },
    { name: 'Undo', icon: Undo2, disabled: !active.undo, run: () => editor.chain().focus().undo().run() },
    { name: 'Redo', icon: Redo2, disabled: !active.redo, run: () => editor.chain().focus().redo().run() },
  ];
  return <div className="editor-toolbar" role="group" aria-label="Note formatting">
    <select className="knowledge-select" aria-label="Paragraph style" value={active.heading} onChange={(event) => {
      const value = Number(event.currentTarget.value);
      if (value === 1 || value === 2 || value === 3) editor.chain().focus().setHeading({ level: value }).run();
      else editor.chain().focus().setParagraph().run();
    }}>
      <option value="0">Paragraph</option><option value="1">Heading 1</option><option value="2">Heading 2</option><option value="3">Heading 3</option>
    </select>
    {commands.map(({ name, icon: Icon, pressed, disabled, run }) => <Button key={name} size="icon" variant="ghost"
      aria-label={name} title={name} aria-pressed={pressed} disabled={disabled}
      onMouseDown={(event) => event.preventDefault()} onClick={run}><Icon size={17} aria-hidden /></Button>)}
    <Button size="small" variant="ghost" onClick={() => onMath(false)}>Inline math</Button>
    <Button size="small" variant="ghost" onClick={() => onMath(true)}>Block math</Button>
    {active.table && <>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().addRowAfter().run()}>Add row</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().addColumnAfter().run()}>Add column</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteRow().run()}>Delete row</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteColumn().run()}>Delete column</Button>
      <Button size="small" variant="ghost" onClick={() => editor.chain().focus().deleteTable().run()}>Delete table</Button>
    </>}
  </div>;
}
