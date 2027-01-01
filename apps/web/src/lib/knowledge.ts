export type Phase = 'unprocessed' | 'queued' | 'parsing' | 'indexing' | 'ready' | 'partial' | 'failed' | 'canceled';

export interface Processing {
  phase: Phase;
  attempts: number;
  completed_units: number;
  total_units: number | null;
  error_code: string | null;
  indexed: boolean;
  embedding_model: string | null;
  has_preview: boolean;
  updated_at: string | null;
}

export interface Locator {
  kind: 'page' | 'slide' | 'section' | 'paragraph' | 'image';
  start: number;
  end: number | null;
  section: string | null;
  image_ref: number | null;
}

export interface Evidence {
  chunk_id: string;
  material_id: string;
  revision_id: string;
  filename: string;
  locator: Locator;
  excerpt: string;
  ordinal: number | null;
}

export interface Preview {
  filename: string;
  material_id: string;
  revision_id: string;
  warnings: string[];
  blocks: { kind: string; text: string; locator: Locator }[];
  next_offset: number | null;
}

export interface KnowledgeConfig {
  provider: 'disabled' | 'openai' | 'anthropic' | 'gemini' | 'offline';
  allow_openai: boolean;
  embedding_model: string | null;
  can_embed: boolean;
  can_tutor: boolean;
  model?: string | null;
}

export interface Conversation {
  id: string;
  title: string;
  source_ids: string[] | null;
}

export interface Turn {
  id: string;
  question: string;
  mode: 'explain' | 'guide';
  source_ids: string[] | null;
  status: 'pending' | 'complete' | 'insufficient' | 'failed' | 'canceled' | 'source_removed';
  answer: string | null;
  error_code: string | null;
  citations: Evidence[];
  sources_changed: boolean;
  created_at: string;
}

export const phaseLabel: Record<Phase, string> = {
  unprocessed: 'Awaiting processing', queued: 'Queued for processing', parsing: 'Extracting content',
  indexing: 'Building search index', ready: 'Ready', partial: 'Partially processed', failed: 'Processing failed', canceled: 'Processing canceled',
};

const issueMessages: Record<string, string> = {
  local_preview_only: 'Text search and preview are available. AI indexing is disabled.',
  external_consent_required: 'Enable OpenAI for this course and reprocess the file to build its AI index.',
  missing_ai_credentials: 'AI credentials are missing. Extracted content is available for text search.',
  invalid_ai_credentials: 'The AI provider rejected the configured credentials.',
  provider_unavailable: 'The AI provider is temporarily unavailable.',
  provider_rejected_request: 'The provider rejected the model or request configuration.',
  provider_invalid_output: 'The AI provider returned an invalid response.',
  provider_incomplete_answer: 'The AI provider did not finish a usable answer.',
  embedding_daily_limit: 'This account reached its daily AI indexing limit. Try reprocessing tomorrow.',
  external_consent_changed: 'Provider consent changed during indexing. Reprocess to build an AI index.',
  parser_isolation_unavailable: 'The parser host is missing required network isolation.',
  embedding_timeout: 'AI indexing timed out. Retry processing.',
  embedding_model_mismatch: 'The provider returned an unexpected embedding model.',
  embedding_dimension_mismatch: 'The embedding dimension is incompatible. Check the configured model and reprocess.',
  invalid_embedding: 'The provider returned an invalid embedding.',
  models_unavailable: 'The local PDF layout models are missing or unavailable.',
  scratch_directory_unsafe: 'The worker’s temporary storage needs administrator attention.',
  parser_unavailable: 'The local document parser is unavailable.',
  ocr_unavailable: 'The local OCR engine or its language data is unavailable.',
  ocr_failed: 'OCR could not read text from this image.',
  parse_failed: 'The parser could not open or extract this document.',
  parse_timeout: 'Document extraction ran past its time limit.',
  document_limit: 'The extracted document exceeds the processing limit.',
  page_limit: 'The document exceeds the supported page count or page dimensions.',
  image_limit: 'This image exceeds the OCR dimensions limit.',
  archive_limit: 'This Office file exceeds the parser’s archive limits.',
  chunk_limit: 'The document exceeds the search indexing limit.',
  no_extractable_text: 'The parser could not find readable text.',
  lease_exhausted: 'Processing was interrupted repeatedly. Retry when the worker is available.',
  original_unavailable: 'The verified original is temporarily unavailable.',
  original_integrity_failed: 'The stored original did not match the verified upload.',
  parser_partial: 'The parser recovered part of the document.',
  page_text_missing: 'Some pages had no extractable text.',
  page_or_slide_location_missing: 'Some blocks lack a reliable page or slide location.',
  table_text_missing: 'Some tables could not be recovered.',
  formula_text_missing: 'Some formulas could not be converted to text.',
  picture_reference_missing: 'Some embedded images could not be located.',
  picture_text_missing: 'Some pictures have no readable text.',
  picture_ocr_failed: 'OCR could not read some embedded pictures.',
  picture_interpretation_unavailable: 'Pictures are referenced. Diagram interpretation is unavailable.',
  embedded_charts_not_interpreted: 'Embedded charts may need to be checked in the original.',
  unclosed_markdown_block: 'The Markdown includes an unfinished code or formula block.',
  unverified_answer: 'The tutor could not verify the supporting evidence. Try asking again.',
  answer_timeout: 'The answer timed out. Try again.',
  sources_changed: 'Sources changed while the tutor was answering. Ask again using the current materials.',
};

export function issueText(code: string) {
  return issueMessages[code] ?? 'The operation could not finish. Try again.';
}

export function locationText(locator: Locator, korean = typeof document !== 'undefined' && document.documentElement.lang === 'ko') {
  const label = (korean ? { page: '페이지', slide: '슬라이드', section: '섹션', paragraph: '텍스트 블록', image: '이미지' }
    : { page: 'Page', slide: 'Slide', section: 'Section', paragraph: 'Text block', image: 'Image' })[locator.kind];
  return `${label} ${locator.start}${locator.end && locator.end !== locator.start ? `–${locator.end}` : ''}${locator.section ? ` · ${locator.section}` : ''}${locator.image_ref && locator.kind !== 'image' ? ` · ${korean ? '이미지' : 'Image'} ${locator.image_ref}` : ''}`;
}

export function isProcessing(phase: Phase | undefined) {
  return phase === 'queued' || phase === 'parsing' || phase === 'indexing';
}
