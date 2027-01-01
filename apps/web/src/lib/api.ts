'use client';

import { browserAuth } from './auth-browser';
import { apiOrigin, authUrl } from './env';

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
      if (request.status >= 200 && request.status < 300) resolve(request.response as Material);
      else reject(apiError(request.status, request.response));
    };
    request.onerror = request.ontimeout = () => reject(new ApiError(503, 'upload_interrupted', 'The upload was interrupted. You can retry it.'));
    request.send(file);
  });
}

export async function materialUrl(courseId: string, materialId: string, signal?: AbortSignal) {
  const { url } = await api<{ url: string; expires_in: number }>(`/courses/${courseId}/files/${materialId}/download`, { method: 'POST', signal });
  const target = new URL(url);
  if (target.origin !== authUrl || !target.pathname.startsWith('/storage/v1/object/sign/course-materials/')) {
    throw new ApiError(503, 'invalid_download', 'The download link could not be verified.');
  }
  return target;
}

export async function downloadFile(courseId: string, materialId: string) {
  const target = await materialUrl(courseId, materialId);
  const link = document.createElement('a');
  link.href = target.href;
  link.referrerPolicy = 'no-referrer';
  document.body.append(link);
  link.click();
  link.remove();
}

export function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1).replace(/\.0$/, '')} KB`;
  return `${(bytes / (1024 ** 2)).toFixed(1).replace(/\.0$/, '')} MB`;
}

export function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value));
}
