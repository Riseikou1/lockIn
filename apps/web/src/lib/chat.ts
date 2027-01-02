import type { Locator } from '@/lib/knowledge';

export type Provider = 'openai' | 'anthropic' | 'gemini';
export type Model = { id: string; name: string; vision: boolean };
export type Connections = {
  catalog: { id: Provider; name: string; models: Model[] }[];
  connections: { provider: Provider; model: string; status: 'connected' | 'invalid'; masked: string; validated_at: string }[];
  default_provider: Provider | null;
  access_mode?: 'pro' | 'byok';
  managed?: { active: boolean; provider: 'openai'; model: string; vision?: boolean };
};
export type Scope = 'general' | 'document' | 'folder';
export type Thread = {
  id: string; title: string; scope: Scope; target_id: string | null; updated_at: string;
};
export type Turn = {
  id: string; question: string; answer: string; provider: Provider; model: string; language: 'en' | 'ko';
  status: 'pending' | 'complete' | 'canceled' | 'failed'; error_code: string | null;
  attachments: string[]; allow_vision: boolean; resumable: boolean;
  sources: { label: string; material_id: string; course_id: string; filename: string; locator: Locator }[];
  coverage: { id: string; name: string; status: 'pending' | 'covered' | 'partial' | 'unavailable' }[];
};
