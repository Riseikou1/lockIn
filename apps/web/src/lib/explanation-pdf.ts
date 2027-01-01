import { materialUrl, type Material } from './api';
import { sections, sourceLabel, unitState, type ExplanationBatch } from './explanations';

const width = 952;
const height = 1346;
const margin = 64;
const font = '"Noto Sans CJK KR", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif';

function wrap(text: string, context: CanvasRenderingContext2D): string[] {
  const rows: string[] = [];
  const segmenter = new Intl.Segmenter(undefined, { granularity: 'grapheme' });
  for (const paragraph of text.split('\n')) {
    let line = '';
    for (const { segment } of segmenter.segment(paragraph)) {
      if (line && context.measureText(line + segment).width > width - 2 * margin) {
        rows.push(line.trimEnd());
        line = '';
      }
      if (line || segment.trim()) line += segment;
    }
    rows.push(line);
  }
  return rows;
}

function jpeg(canvas: HTMLCanvasElement): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => canvas.toBlob((blob) => {
    if (blob) void blob.arrayBuffer().then(resolve, reject);
    else reject(new Error('Could not render the explanation.'));
  }, 'image/jpeg', 0.9));
}

export async function exportExplanationPdf(file: Material, batch: ExplanationBatch) {
  const { PDFDocument, PDFName } = await import('pdf-lib');
  const { href } = await materialUrl(file.course_id, file.id);
  const response = await fetch(href, { cache: 'no-store', referrerPolicy: 'no-referrer' });
  if (!response.ok) throw new Error('Could not load the original PDF.');
  const original = await PDFDocument.load(await response.arrayBuffer(), { updateMetadata: false });
  const output = await PDFDocument.create();
  const t = (english: string, korean: string) => batch.options.language === 'ko' ? korean : english;
  output.setTitle(`${file.display_name} – ${t('Study explanations', '학습 설명')}`);
  output.setCreator('LockIn');
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (!context) throw new Error('PDF export is unavailable in this browser.');
  await document.fonts.ready;
  for (const unit of batch.units) {
    if (unit.locator.kind !== 'page') continue;
    const number = unit.locator.start;
    const [page] = await output.copyPages(original, [number - 1]);
    page.node.delete(PDFName.of('Annots'));
    page.node.delete(PDFName.of('AA'));
    output.addPage(page);
    let y = margin;
    let continuation = 0;
    function begin() {
      if (!context) return;
      context.fillStyle = '#fff';
      context.fillRect(0, 0, width, height);
      context.fillStyle = '#245750';
      context.font = `bold 30px ${font}`;
      context.fillText(`${sourceLabel(unit.locator, t)} · ${t('Explanation', '설명')}${continuation ? ` · ${continuation + 1}` : ''}`, margin, margin);
      y = margin + 52;
    }
    async function emit() {
      const image = await output.embedJpg(await jpeg(canvas));
      const sheet = output.addPage([595, 842]);
      sheet.drawImage(image, { x: 0, y: 0, width: sheet.getWidth(), height: sheet.getHeight() });
      continuation += 1;
    }
    begin();
    const groups = unit.result ? sections(unit.result, t) : [{ title: t('Coverage', '처리 범위'), lines: [unitState(unit, t)] }];
    if (batch.provider === 'offline') groups.unshift({ title: t('Offline sample', '오프라인 예시'), lines: [] });
    if (unit.truncated) groups.push({ title: t('Source limitation', '원문 제한'),
      lines: [t('Only the first part of this unit fit the source budget.', '입력 제한으로 일부 원문만 사용되었습니다.')] });
    for (const group of groups) {
      if (y > height - margin - 66) { await emit(); begin(); }
      context.font = `bold 24px ${font}`;
      context.fillStyle = '#245750';
      context.fillText(group.title, margin, y);
      y += 40;
      context.font = `22px ${font}`;
      context.fillStyle = '#172222';
      for (const line of group.lines.flatMap((text) => wrap(text, context))) {
        if (y > height - margin) {
          await emit();
          begin();
          context.font = `22px ${font}`;
          context.fillStyle = '#172222';
        }
        context.fillText(line, margin, y);
        y += 33;
      }
      y += 21;
    }
    await emit();
  }
  const bytes = await output.save();
  const blob = new Blob([new Uint8Array(bytes)], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const download = document.createElement('a');
  download.href = url;
  download.download = `${file.display_name.replace(/\.pdf$/i, '')}-study.pdf`;
  download.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
