import type { JSONContent } from '@tiptap/react';
import type { Draft } from './learning';

function escape(text: string) {
  return text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replace(/[\\`*_~{}[\]()#+.!|=\-$]/g, '\\$&');
}

function fence(value: string, minimum: number) {
  const longest = Math.max(0, ...(value.match(/`+/g) ?? []).map((run) => run.length));
  return '`'.repeat(Math.max(longest + 1, minimum));
}

function markdown(node: JSONContent): string {
  const children = node.content ?? [];
  const inline = () => children.map(markdown).join('');
  const blocks = () => children.map(markdown).join('\n\n');
  switch (node.type) {
    case 'doc': return blocks();
    case 'paragraph': return inline();
    case 'heading': return `${'#'.repeat(node.attrs?.level ?? 1)} ${inline()}`;
    case 'blockquote': return blocks().split('\n').map((line) => `> ${line}`).join('\n');
    case 'codeBlock': {
      const text = children.map((child) => child.text ?? '').join('');
      const boundary = fence(text, 3);
      return `${boundary}${node.attrs?.language ?? ''}\n${text}\n${boundary}`;
    }
    case 'orderedList':
    case 'bulletList':
    case 'taskList': return children.map((item, index) => {
      const prefix = node.type === 'orderedList' ? `${(node.attrs?.start ?? 1) + index}. `
        : node.type === 'taskList' ? `- [${item.attrs?.checked ? 'x' : ' '}] ` : '- ';
      const [first, ...rest] = markdown(item).split('\n');
      return [prefix + first, ...rest.map((line) => ' '.repeat(prefix.length) + line)].join('\n');
    }).join('\n');
    case 'taskItem':
    case 'listItem': return children.map(markdown).join('\n');
    case 'table': {
      const rows = children.map((row) => (row.content ?? []).map((cell) => (cell.content ?? []).map(markdown).join(' ')));
      if (!rows.length) return '';
      const width = Math.max(...rows.map((row) => row.length));
      const render = (row: string[]) => `| ${Array.from({ length: width }, (_, index) => (row[index] ?? '').replaceAll('\n', ' ')).join(' | ')} |`;
      return [render(rows[0]), render(Array.from({ length: width }, () => '---')), ...rows.slice(1).map(render)].join('\n');
    }
    case 'inlineMath': return `$${String(node.attrs?.latex ?? '').replaceAll('$', '\\$')}$`;
    case 'blockMath': return `$$\n${String(node.attrs?.latex ?? '').replaceAll('$', '\\$')}\n$$`;
    case 'horizontalRule': return '---';
    case 'hardBreak': return '  \n';
    case 'text': {
      const value = node.text ?? '';
      if (node.marks?.some((mark) => mark.type === 'code')) {
        const boundary = fence(value, 1);
        return `${boundary} ${value} ${boundary}`;
      }
      return (node.marks ?? []).reduce((text, mark) => {
        const wrapper = { bold: '**', italic: '*', strike: '~~', highlight: '==' }[mark.type as string];
        return wrapper ? wrapper + text + wrapper : text;
      }, escape(value));
    }
    default: return '';
  }
}

export function downloadMarkdown(note: Draft) {
  const citations = note.citations.map((citation, index) => citation.available
    ? `${index + 1}. ${escape(citation.filename ?? 'Course material')} — ${escape(citation.excerpt ?? '')}`
    : `${index + 1}. Source unavailable`).join('\n');
  const body = `# ${escape(note.title)}\n\n${markdown(note.document)}${citations ? `\n\n## Sources\n\n${citations}` : ''}\n`;
  const url = URL.createObjectURL(new Blob([body], { type: 'text/markdown;charset=utf-8' }));
  const link = Object.assign(document.createElement('a'), { href: url, download: `${note.title.replace(/[^\p{L}\p{N} ._-]/gu, '_')}.md` });
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
