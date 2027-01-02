// Only cache navigation summaries. Editors, answers, processing state, and AI
// credentials always read fresh data through useResource.
export function cacheableResource(path: string): boolean {
  const route = path.split('?')[0];
  return /^\/(folders|limits|library\/(files|activity))$/.test(route)
    || /^\/courses\/[^/]+(?:\/files|\/learning\/(notes|topics|quizzes|attempts|decks))?$/.test(route);
}

export const RESOURCE_CHANGED = 'lockin:resource-changed';

export class ResourceCache {
  private entries = new Map<string, { data: unknown; expires: number }>();
  private pending = new Map<string, { promise: Promise<unknown>; controller: AbortController }>();
  private generation = 0;

  constructor(private load: (path: string, signal: AbortSignal) => Promise<unknown>,
    private clock = Date.now, private ttl = 30_000) {}

  peek<T>(path: string): T | undefined {
    const entry = this.entries.get(path);
    return entry && entry.expires > this.clock() ? entry.data as T : undefined;
  }

  async get<T>(path: string, force = false): Promise<T> {
    const cached = this.peek<T>(path);
    if (!force && cached !== undefined) return cached;
    const existing = this.pending.get(path);
    if (existing) return existing.promise as Promise<T>;
    const generation = this.generation;
    const controller = new AbortController();
    const promise = this.load(path, controller.signal).then((data) => {
      if (this.generation === generation) {
        this.entries.delete(path);
        this.entries.set(path, { data, expires: this.clock() + this.ttl });
        if (this.entries.size > 80) this.entries.delete(this.entries.keys().next().value!);
      }
      return data;
    }).finally(() => {
      if (this.pending.get(path)?.promise === promise) this.pending.delete(path);
    });
    this.pending.set(path, { promise, controller });
    return promise as Promise<T>;
  }

  clear(abort = false) {
    this.generation++;
    this.entries.clear();
    if (abort) for (const request of this.pending.values()) request.controller.abort();
    this.pending.clear();
  }
}
