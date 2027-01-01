export type UnitLocator = { kind: 'page' | 'slide' | 'section'; start: number; section?: string | null };
export type Explanation = {
  summary: string;
  concepts: string[];
  definitions: string[];
  equations: string[];
  visual_interpretation: string[];
  supplementary_example: string;
  remember: string[];
  comprehension_question: string;
  quote: string;
};
export type ExplanationUnit = {
  ordinal: number;
  locator: UnitLocator;
  status: 'queued' | 'working' | 'ready' | 'unavailable' | 'failed' | 'canceled';
  truncated: boolean;
  error_code: string | null;
  result: Explanation | null;
};
export type ExplanationOptions = {
  language: 'en' | 'ko';
  detail: 'brief' | 'standard' | 'deep';
  units: number[] | null;
  force: boolean;
  vision?: boolean;
};
export type ExplanationJob = {
  id: string;
  revision_id: string;
  options: ExplanationOptions;
  provider: 'openai' | 'anthropic' | 'gemini' | 'offline' | 'disabled';
  model: string;
  status: 'active' | 'paused' | 'canceled';
  warnings: string[];
  created_at: string;
};
export type ExplanationBatch = ExplanationJob & { units: ExplanationUnit[] };
export type ExplanationCatalog = {
  revision_id: string;
  provider: ExplanationJob['provider'];
  warnings: string[];
  units: { ordinal: number; locator: UnitLocator; has_text: boolean }[];
};
export type Translate = (english: string, korean: string) => string;

export function sourceLabel(unit: UnitLocator, t: Translate) {
  if (unit.kind === 'section') return unit.section || t(`Section at block ${unit.start}`, `블록 ${unit.start}의 섹션`);
  return unit.kind === 'page' ? t(`Page ${unit.start}`, `${unit.start}페이지`) : t(`Slide ${unit.start}`, `슬라이드 ${unit.start}`);
}

export function sections(result: Explanation, t: Translate) {
  return [
    { title: t('Summary', '요약'), lines: [result.summary] },
    { title: t('Key concepts', '핵심 개념'), lines: result.concepts },
    { title: t('Definitions', '정의'), lines: result.definitions },
    { title: t('Equations and variables', '수식 및 변수'), lines: result.equations },
    { title: t('Tables and diagrams', '표 및 도표'), lines: result.visual_interpretation },
    { title: t('Supplementary example', '보충 예시'), lines: [result.supplementary_example] },
    { title: t('Remember', '기억할 내용'), lines: result.remember },
    { title: t('Comprehension check', '이해도 확인'), lines: [result.comprehension_question] },
    { title: t('Original source excerpt', '원문 발췌'), lines: [result.quote] },
  ].map((section) => ({ ...section, lines: section.lines.filter((line) => line.trim()) })).filter(({ lines }) => lines.length);
}

export function unitState(unit: ExplanationUnit, t: Translate) {
  if (unit.status === 'unavailable') return t('This unit has no usable extracted text.', '이 부분에 사용할 수 있는 추출 텍스트가 없습니다.');
  if (unit.status === 'failed') return t('Generation failed. Try regenerating this unit.', '생성에 실패했습니다. 이 부분을 다시 생성하세요.');
  if (unit.status === 'canceled') return t('Generation was canceled.', '생성이 취소되었습니다.');
  return unit.status === 'working' ? t('Generating explanation…', '설명 생성 중…') : t('Queued for generation', '생성 대기 중');
}

export function limitation(code: string, t: Translate) {
  switch (code) {
    case 'pdf_text_only': return t('Local extraction reads the PDF text layer. Scans and diagrams may require image sharing.', 'PDF의 텍스트 레이어를 추출합니다. 스캔본이나 도표는 이미지 공유가 필요할 수 있습니다.');
    case 'office_visuals_omitted': return t('Embedded images, charts, and diagrams were skipped.', '삽입된 이미지, 차트 및 도표는 추출하지 않았습니다.');
    case 'docx_layout_omitted': return t('Sections follow document order. Word page numbers depend on layout.', '문서의 섹션 순서를 유지합니다. Word 페이지 번호는 화면 배치에 따라 달라집니다.');
    case 'visual_content_omitted': return t('Some content has no readable text layer.', '일부 내용에 읽을 수 있는 텍스트 레이어가 없습니다.');
    case 'unit_truncated': return t('A page or section exceeded its text limit and was shortened.', '텍스트 길이 제한을 초과한 페이지 또는 섹션의 일부가 생략되었습니다.');
    case 'unit_unreadable': return t('Some pages or sections could not be extracted.', '일부 페이지나 섹션을 추출하지 못했습니다.');
    case 'document_limit': return t('Only the first 60 sections were extracted.', '처음 60개 섹션만 추출했습니다.');
    case 'lexical_limit': return t('Only part of this document is searchable. Open the full extracted text to review it.', '문서의 일부만 검색할 수 있습니다. 전체 추출 내용을 열어 확인하세요.');
    case 'original_page_count_unknown': return t('This revision predates original page counts. Reprocess to check trailing pages.', '이 버전에는 원본 페이지 수가 없습니다. 끝부분을 확인하려면 다시 처리하세요.');
    case 'unmapped_source_blocks': return t('Some extracted blocks lack page or slide references.', '일부 추출 블록에 페이지 또는 슬라이드 정보가 없습니다.');
    case 'section_limit': return t('Only the first 150 sections are listed.', '처음 150개 섹션만 표시됩니다.');
    case 'encrypted_pdf': return t('Remove the PDF password before extracting text.', '텍스트를 추출하려면 PDF 비밀번호를 해제하세요.');
    case 'page_limit': return t('This PDF or slide deck exceeds the 60-page limit.', 'PDF 또는 슬라이드의 60페이지 한도를 초과했습니다.');
    case 'extraction_limit': return t('The file exceeded processing time or memory limits.', '파일 처리 시간 또는 메모리 한도를 초과했습니다.');
    case 'extraction_failed': return t('This file could not be read.', '파일을 읽을 수 없습니다.');
    default: return t(code.replaceAll('_', ' '), '이 자료의 일부 내용은 추출할 수 없습니다.');
  }
}
