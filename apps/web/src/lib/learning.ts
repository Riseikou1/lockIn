import { serviceError } from './api-errors';

import type { JSONContent } from '@tiptap/react';
import type { Locator } from './knowledge';

export type GenerationKind = 'notes' | 'quiz' | 'cards' | 'topics';
export type QuestionKind = 'choice' | 'boolean' | 'short' | 'blank';
export type Difficulty = 'beginner' | 'intermediate' | 'advanced';
export type Rating = 'again' | 'hard' | 'good' | 'easy';
export type GenerateFrom = { kind: GenerationKind; source?: string; topic?: string };

export interface Citation {
  chunk_id: string;
  material_id: string;
  revision_id: string;
  available: boolean;
  filename?: string | null;
  locator?: Locator | null;
  excerpt?: string | null;
}

export interface NoteSummary {
  id: string;
  title: string;
  revision: number;
  updated_at: string;
}

export interface Note extends NoteSummary {
  document: JSONContent;
  citations: Citation[];
}

export interface Draft {
  title: string;
  document: JSONContent;
  citations: Citation[];
}

export interface Objective { id: string; description: string }

export interface Topic {
  id: string;
  name: string;
  description: string;
  parent_id: string | null;
  citations: Citation[];
  objectives: Objective[];
}

export interface Job {
  id: string;
  kind: GenerationKind | 'grade';
  status: 'pending' | 'complete' | 'failed' | 'canceled';
  error_code?: string;
  created_at: string;
  result?: { artifact_id?: string; draft?: Draft; topics?: (Pick<Topic, 'name' | 'citations'> & { objectives: string[] })[] };
}

export interface Quiz { id: string; title: string; language: string; created_at: string }

export interface Grade {
  method: 'objective' | 'rubric' | 'ungradable';
  awarded_points: number;
  maximum_points: number;
  explanation: string;
  missing_concepts: string[];
  misconceptions: string[];
}

export interface Question {
  id: string;
  kind: QuestionKind;
  prompt: string;
  options: string[];
  difficulty: Difficulty;
  answer: string;
  flagged: boolean;
  grade?: Grade;
  accepted?: string[];
  explanation?: string;
  citations?: Citation[];
}

export interface AttemptSummary {
  id: string;
  quiz_id: string;
  revision: number;
  status: 'in_progress' | 'grading' | 'submitted';
  score?: number | null;
  created_at: string;
  submitted_at?: string | null;
}

export interface Attempt extends AttemptSummary {
  questions: Question[];
  grading_job_id?: string;
  grading_error?: string;
}

export interface Deck { id: string; title: string; topic_id: string | null; created_at: string }
export interface Card { id: string; front: string; back: string; due_at: string; citations: Citation[] }
export interface ReviewSession { id: string; deck_id: string; created_at: string; finished_at: string | null }
export interface Review { id: string; card_id: string; rating: Rating; reviewed_at: string; due_at: string }

export interface Mastery {
  id: string;
  name: string;
  score: number | null;
  level: 'no_evidence' | 'weak' | 'developing' | 'proficient' | 'strong';
  graded_questions: number;
  attempts: number;
  review_count: number;
  last_assessment: string | null;
  last_practice: string | null;
  quiz_average: number | null;
  review_average: number | null;
  first_objective: number;
  repeated_questions: number;
  rubric_questions: number;
  flagged_questions: number;
  ungradable_questions: number;
}

export interface Progress {
  version: number;
  course_score: number | null;
  assessed_topics: number;
  total_topics: number;
  topics: Mastery[];
  attempts: { id: string; quiz_id: string; title: string; score: number | null; submitted_at: string }[];
  reviews: { id: string; deck_id: string; title: string; rating: Rating; reviewed_at: string; due_at: string }[];
}

export const questionLabels: Record<QuestionKind, string> = {
  choice: 'Multiple choice', boolean: 'True or false', short: 'Short answer', blank: 'Fill in the blank',
};

export const jobsLabels: Record<Job['kind'], string> = {
  notes: 'Study notes', quiz: 'Quiz', cards: 'Flashcards', topics: 'Topic extraction', grade: 'Short-answer grading',
};

type Translate = (english: string, korean: string) => string;

export function questionLabel(kind: QuestionKind, t: Translate) {
  return t(questionLabels[kind], {
    choice: '객관식', boolean: '참·거짓', short: '단답형', blank: '빈칸 채우기',
  }[kind]);
}

export function jobLabel(kind: Job['kind'], t: Translate) {
  return t(jobsLabels[kind], {
    notes: '학습 노트', quiz: '퀴즈', cards: '플래시카드', topics: '주제 추출', grade: '서술형 채점',
  }[kind]);
}

export function recallLabel(rating: Rating, t: Translate) {
  return t({ again: 'Again', hard: 'Hard', good: 'Good', easy: 'Easy' }[rating], {
    again: '다시', hard: '어려움', good: '보통', easy: '쉬움',
  }[rating]);
}

const problems: Record<string, string> = {
  insufficient_learning_evidence: 'There is too little supporting text for this request. Select additional materials or reduce the question count.',
  invalid_learning_citation: 'The generated output contained an unverifiable citation.',
  invalid_learning_output: 'The generated output did not pass validation.',
  duplicate_learning_question: 'The generated questions included a duplicate.',
  invalid_rubric_output: 'The grading response did not match the rubric. Your answers are saved.',
  sources_changed: 'Supporting material changed or was removed. Generate again with current sources.',
  learning_timeout: 'This request timed out. Try again.',
  provider_timeout: 'The AI provider timed out. Try again.',
  provider_invalid_output: 'The AI provider returned invalid structured data.',
  provider_unavailable: 'The AI provider is temporarily unavailable. Try again.',
  external_consent_required: 'Approve sharing these materials with your selected AI provider.',
  external_consent_changed: 'External AI consent changed while the request was running.',
  grading_input_limit: 'Shorten the written responses and try submitting again.',
};

export function jobProblem(code?: string) {
  if (typeof document !== 'undefined' && document.documentElement.lang === 'ko') return serviceError(code);
  return (code && problems[code]) || 'The request could not finish. Try again.';
}
