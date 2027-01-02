'use client';

import { serviceError } from './api-errors';
import { browserAuth } from './auth-browser';
import { apiOrigin } from './env';
import { RESOURCE_CHANGED } from './resource-cache';

import type { Processing } from "./knowledge";

export interface Course {
  id: string;
  title: string;
  description: string;
  status: 'active' | 'deleting';
  created_at: string;
  updated_at: string;
  parent_id: string | null;
  trashed_at: string | null;
}

export interface Material {
  id: string;
  upload_id: string;
  course_id: string;
  display_name: string;
  extension: string;
  media_type: string;
  size_bytes: number;
  status: 'uploading' | 'uploaded' | 'failed' | 'deleting';
  processing: Processing | null;
  library_folder_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface Profile { id: string; email: string | null; provider: string | null }
export interface Limits { max_upload_bytes: number; allowed_extensions: string[] }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId?: string) { super(message); }
}

export function errorText(error: unknown) {
  if (typeof document !== 'undefined' && document.documentElement.lang === 'ko') return serviceError(error instanceof ApiError ? error.code : undefined);
  return error instanceof ApiError ? error.message : 'The request could not be completed. Check your connection and try again.';
}

async function accessToken() {
  const { data, error } = await browserAuth().auth.getSession();
  if (error || !data.session) throw new ApiError(401, 'unauthorized', 'Your session has ended. Sign in again.');
  if (!apiOrigin) throw new ApiError(503, 'api_unconfigured', 'The workspace API is not configured.');
  return data.session.access_token;
}

function apiError(status: number, payload: unknown) {
  const body = payload as { error?: { code?: string; message?: string; request_id?: string } } | null;
  return new ApiError(status, body?.error?.code ?? 'request_failed',
    body?.error?.message ?? 'The workspace could not complete this request. Try again.', body?.error?.request_id);
}

export async function api<T>(path: string, options: { method?: string; body?: object; signal?: AbortSignal } = {}): Promise<T> {
  const token = await accessToken();
  const headers = new Headers({ Authorization: `Bearer ${token}` });
  if (options.body) headers.set('Content-Type', 'application/json');
  const response = await fetch(`${apiOrigin}/v1${path}`, {
    method: options.method ?? 'GET', headers, signal: options.signal,
    body: options.body ? JSON.stringify(options.body) : undefined, cache: 'no-store',
  });
  if (response.ok && options.method && options.method !== 'GET') window.dispatchEvent(new Event(RESOURCE_CHANGED));
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw apiError(response.status, body);
  return body as T;
}

export async function uploadFile(courseId: string, id: string, file: File, progress: (percent: number) => void): Promise<Material> {
  const token = await accessToken();
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('PUT', `${apiOrigin}/v1/courses/${courseId}/files/uploads/${id}`);
    request.setRequestHeader('Authorization', `Bearer ${token}`);
    request.setRequestHeader('Content-Type', 'application/octet-stream');
    request.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    request.responseType = 'json';
    request.timeout = 180_000;
    request.upload.onprogress = (event) => { if (event.lengthComputable) progress(Math.round(100 * event.loaded / event.total)); };
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) {
        window.dispatchEvent(new Event(RESOURCE_CHANGED));
        resolve(request.response as Material);
      }
      else reject(apiError(request.status, request.response));
    };
    request.onerror = request.ontimeout = () => reject(new ApiError(503, 'upload_interrupted', 'The upload was interrupted. You can retry it.'));
    request.send(file);
  });
}

export async function materialContent(courseId: string, materialId: string, signal?: AbortSignal) {
  const token = await accessToken();
  const response = await fetch(`${apiOrigin}/v1/courses/${courseId}/files/${materialId}/content`, {
    headers: { Authorization: `Bearer ${token}` }, signal, cache: 'no-store',
  });
  if (!response.ok) throw apiError(response.status, await response.json().catch(() => null));
  return response;
}

export async function downloadFile(courseId: string, materialId: string, name = 'document') {
  const response = await materialContent(courseId, materialId);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1).replace(/\.0$/, '')} KB`;
  return `${(bytes / (1024 ** 2)).toFixed(1).replace(/\.0$/, '')} MB`;
}

export function formatDate(value: string) {
  return new Intl.DateTimeFormat(typeof document === 'undefined' ? undefined : document.documentElement.lang, { dateStyle: 'medium' }).format(new Date(value));
}

export async function apiStream(path: string, payload: object, signal: AbortSignal,
  receive: (event: Record<string, unknown>) => void) {
  const token = await accessToken();
  const response = await fetch(`${apiOrigin}/v1${path}`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(payload), signal, cache: 'no-store',
  });
  if (!response.ok) throw apiError(response.status, await response.json().catch(() => null));
  if (response.headers.get('content-type')?.includes('application/json')) {
    receive({ type: 'turn', turn: await response.json() });
    return;
  }
  if (!response.body) throw new ApiError(503, 'stream_unavailable', 'The stream is unavailable.');
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let partial = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      partial += value;
      const lines = partial.split('\n');
      partial = lines.pop() ?? '';
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line) as Record<string, unknown>;
        if (event.type === 'error') throw apiError(422, { error: event });
        receive(event);
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
