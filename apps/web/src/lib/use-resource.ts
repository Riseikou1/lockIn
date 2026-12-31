'use client';

import { useCallback, useEffect, useState } from 'react';
import { api, ApiError, errorText } from './api';

export function useResource<T>(path: string) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ path: string; revision: number; data?: T; error?: string; status?: number }>({ path, revision: -1 });
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setState({ path, revision, data });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setState((previous) => ({ path, revision,
        data: previous.path === path ? previous.data : undefined,
        error: errorText(error), status: error instanceof ApiError ? error.status : undefined,
      }));
    });
    return () => controller.abort();
  }, [path, revision]);

  const current = state.path === path ? state : undefined;
  return { ...current, loading: current?.revision !== revision, refresh };
}
