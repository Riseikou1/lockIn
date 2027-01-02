'use client';

import { useCallback, useEffect, useState } from 'react';
import { api, ApiError, errorText } from './api';
import { cacheableResource } from './resource-cache';
import { useResourceCache } from '@/components/resource-cache';

export function useResource<T>(path: string | null) {
  const cache = useResourceCache();
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ path: string | null; revision: number; data?: T; error?: string; status?: number; requestId?: string }>({ path, revision: -1 });
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const request = cache && cacheableResource(path)
      ? cache.get<T>(path, revision > 0) : api<T>(path, { signal: controller.signal });
    request.then((data) => {
      if (!controller.signal.aborted) setState({ path, revision, data });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setState((previous) => ({ path, revision,
        data: previous.path === path ? previous.data : undefined,
        error: errorText(error), status: error instanceof ApiError ? error.status : undefined,
        requestId: error instanceof ApiError ? error.requestId : undefined,
      }));
    });
    return () => controller.abort();
  }, [path, revision, cache]);

  const current = state.path === path ? state : undefined;
  // null is a completed empty response (for example, no study plan yet).
  // Only undefined means that no response has arrived.
  const data = current?.data !== undefined ? current.data
    : (path && cache && cacheableResource(path) ? cache.peek<T>(path) : undefined);
  return { ...current, data, loading: !!path && current?.revision !== revision, refresh };
}
