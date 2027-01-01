'use client';

import { useCallback, useEffect, useState } from 'react';
import { api, ApiError, errorText } from './api';

export function useResource<T>(path: string | null) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ path: string | null; revision: number; data?: T; error?: string; status?: number; requestId?: string }>({ path, revision: -1 });
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setState({ path, revision, data });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setState((previous) => ({ path, revision,
        data: previous.path === path ? previous.data : undefined,
        error: errorText(error), status: error instanceof ApiError ? error.status : undefined,
        requestId: error instanceof ApiError ? error.requestId : undefined,
      }));
    });
    return () => controller.abort();
  }, [path, revision]);

  const current = state.path === path ? state : undefined;
  return { ...current, loading: !!path && current?.revision !== revision, refresh };
}
