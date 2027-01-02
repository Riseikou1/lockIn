import assert from 'node:assert/strict';
import test from 'node:test';
import { ResourceCache, cacheableResource } from '../../src/lib/resource-cache.ts';

test('repeated section visits and concurrent consumers reuse one request', async () => {
  let requests = 0;
  const cache = new ResourceCache(async () => { requests++; return [{ id: 'folder' }]; });
  const [first, second] = await Promise.all([cache.get('/folders'), cache.get('/folders')]);
  assert.deepEqual(first, second);
  assert.deepEqual(cache.peek('/folders'), first);
  await cache.get('/folders');
  assert.equal(requests, 1);
  await cache.get('/folders', true);
  assert.equal(requests, 2);
});

test('expired summaries reload and mutations invalidate them immediately', async () => {
  let now = 0, requests = 0;
  const cache = new ResourceCache(async () => ++requests, () => now, 30_000);
  await cache.get('/folders');
  now = 30_001;
  assert.equal(cache.peek('/folders'), undefined);
  assert.equal(await cache.get('/folders'), 2);
  cache.clear();
  assert.equal(cache.peek('/folders'), undefined);
  assert.equal(await cache.get('/folders'), 3);
});

test('a response started before mutation cannot repopulate invalidated cache', async () => {
  let finish;
  const cache = new ResourceCache(() => new Promise((resolve) => { finish = resolve; }));
  const oldRequest = cache.get('/folders');
  cache.clear();
  finish(['old']);
  await oldRequest;
  assert.equal(cache.peek('/folders'), undefined);
});

test('account caches are isolated and logout cancels in-flight work', async () => {
  const first = new ResourceCache(async () => ['private student data']);
  const second = new ResourceCache(async () => ['another account']);
  await first.get('/folders');
  assert.equal(second.peek('/folders'), undefined);
  let signal;
  const pending = new ResourceCache(async (_path, requestSignal) => { signal = requestSignal; return []; });
  const request = pending.get('/folders');
  pending.clear(true);
  assert.equal(signal.aborted, true);
  await request;
  assert.equal(pending.peek('/folders'), undefined);
});

test('errors are not cached and editors, quiz answers, processing, and credentials stay fresh', async () => {
  let requests = 0;
  const cache = new ResourceCache(async () => { requests++; throw Error('offline'); });
  await assert.rejects(cache.get('/folders'));
  await assert.rejects(cache.get('/folders'));
  assert.equal(requests, 2);
  for (const path of ['/courses/id/learning/notes/note-id', '/courses/id/learning/attempts/attempt-id',
    '/courses/id/learning/decks/deck-id/cards', '/courses/id/files/file-id/processing', '/ai/connections', '/chat/id/turns']) {
    assert.equal(cacheableResource(path), false, path);
  }
  for (const path of ['/folders', '/library/files?folder=id', '/library/activity?kind=note', '/courses/id',
    '/courses/id/learning/notes?q=hello', '/courses/id/learning/decks']) assert.equal(cacheableResource(path), true, path);
});
