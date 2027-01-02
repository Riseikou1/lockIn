'use client';

import { createContext, useContext, useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { ResourceCache, RESOURCE_CHANGED } from '@/lib/resource-cache';

const Cache = createContext<ResourceCache | null>(null);
export function useResourceCache() { return useContext(Cache); }

export function ResourceCacheProvider({ children }: { children: React.ReactNode }) {
  const [cache] = useState(() => new ResourceCache((path, signal) => api(path, { signal })));
  useEffect(() => {
    const invalidate = () => cache.clear();
    window.addEventListener(RESOURCE_CHANGED, invalidate);
    return () => { window.removeEventListener(RESOURCE_CHANGED, invalidate); cache.clear(true); };
  }, [cache]);
  return <Cache.Provider value={cache}>{children}</Cache.Provider>;
}
