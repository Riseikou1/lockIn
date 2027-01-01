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
};
export type ExplanationJob = {
  id: string;
  revision_id: string;
  options: ExplanationOptions;
  provider: 'openai' | 'offline' | 'disabled';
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
    case 'original_page_count_unknown': return t('This revision predates original page counts. Reprocess to check trailing pages.', '이 버전에는 원본 페이지 수가 없습니다. 끝부분을 확인하려면 다시 처리하세요.');
    case 'unmapped_source_blocks': return t('Some extracted blocks lack page or slide references.', '일부 추출 블록에 페이지 또는 슬라이드 정보가 없습니다.');
    case 'section_limit': return t('Only the first 150 sections are listed.', '처음 150개 섹션만 표시됩니다.');
    default: return code.replaceAll('_', ' ');
  }
}
