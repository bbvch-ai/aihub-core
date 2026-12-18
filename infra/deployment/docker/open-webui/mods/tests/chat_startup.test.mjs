import assert from 'node:assert/strict';
import test from 'node:test';
import { ChatStartupBridge, maxDraftLength } from '../chat_startup.mjs';

// A store with Svelte's contract: subscribe calls back at once with the current value, set notifies every listener.
function store(value) {
  const listeners = new Set();
  return {
    set(next) { value = next; listeners.forEach(listener => listener(value)); },
    subscribe(listener) { listeners.add(listener); listener(value); return () => listeners.delete(listener); },
    get listenerCount() { return listeners.size; }
  };
}

function harness({ models = [], withDesktopEvent = true } = {}) {
  const posted = [];
  const saved = new Map();
  const desktopEvents = [];
  const stores = { models: store(models) };
  if (withDesktopEvent) stores.desktopEvent = { set: event => desktopEvents.push(event) };
  const bridge = new ChatStartupBridge({
    stores, post: message => posted.push(message), storage: { setItem: (key, value) => saved.set(key, value) }
  });
  return { bridge, stores, posted, saved, desktopEvents };
}

const draft = (text, send = false) => ({ type: 'aihub:chat:draft', version: 1, text, send });
const twoModels = [{ id: 'a' }, { id: 'b' }];

test('reports the start with what the hand-over can do', () => {
  const h = harness();
  h.bridge.start();
  assert.deepEqual(h.posted, [{ type: 'aihub:chat:started', version: 1, capabilities: { prefill: true, send: true } }]);
});

test('does not offer sending when Open WebUI has no desktop event store', () => {
  const h = harness({ withDesktopEvent: false });
  h.bridge.start();
  assert.equal(h.posted[0].capabilities.send, false);
});

test('waits for the loaded model list instead of the empty list it starts with', () => {
  const h = harness();
  h.bridge.start();
  assert.equal(h.posted.length, 1);
  h.stores.models.set(twoModels);
  assert.deepEqual(h.posted[1], { type: 'aihub:chat:models', version: 1, count: 2, taken: null });
});

test('reports a loaded empty list, which a user without assistants gets', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set([]);
  assert.equal(h.posted[1].count, 0);
});

test('reports at once when the models were already loaded', () => {
  const h = harness({ models: twoModels });
  h.bridge.start();
  assert.equal(h.posted[1].type, 'aihub:chat:models');
});

test('reports the models once and stops listening', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set(twoModels);
  h.stores.models.set([{ id: 'c' }]);
  assert.equal(h.posted.length, 2);
  assert.equal(h.stores.models.listenerCount, 0);
});

test('leaves typed text as the draft Open WebUI restores', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer'));
  h.stores.models.set(twoModels);
  assert.deepEqual(JSON.parse(h.saved.get('chat-input')), { prompt: 'Summarise the offer' });
  assert.deepEqual(h.posted[1].taken, { text: 'Summarise the offer', sent: false });
  assert.deepEqual(h.desktopEvents, []);
});

test('sends a queued message through Open WebUI\'s own query event', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer', true));
  h.stores.models.set(twoModels);
  assert.deepEqual(h.desktopEvents, [{ type: 'query', data: { query: 'Summarise the offer' } }]);
  assert.equal(h.saved.size, 0);
  assert.deepEqual(h.posted[1].taken, { text: 'Summarise the offer', sent: true });
});

test('keeps a queued message as a draft when there is no assistant to send it to', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Hello', true));
  h.stores.models.set([]);
  assert.deepEqual(h.desktopEvents, []);
  assert.deepEqual(h.posted[1].taken, { text: 'Hello', sent: false });
});

test('keeps a queued message as a draft when sending is not available', () => {
  const h = harness({ withDesktopEvent: false });
  h.bridge.start();
  h.bridge.receive(draft('Hello', true));
  h.stores.models.set(twoModels);
  assert.equal(JSON.parse(h.saved.get('chat-input')).prompt, 'Hello');
});

test('takes the latest draft and nothing after the hand-over', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('first'));
  h.bridge.receive(draft('second'));
  h.stores.models.set(twoModels);
  h.bridge.receive(draft('too late'));
  assert.equal(JSON.parse(h.saved.get('chat-input')).prompt, 'second');
});

test('hands over nothing for blank text', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('   ', true));
  h.stores.models.set(twoModels);
  assert.equal(h.posted[1].taken, null);
  assert.equal(h.saved.size, 0);
});

test('ignores malformed drafts', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive({ type: 'aihub:chat:draft', version: 2, text: 'wrong version', send: false });
  h.bridge.receive({ type: 'aihub:chat:draft', version: 1, text: 42, send: false });
  h.bridge.receive({ type: 'aihub:chat:draft', version: 1, text: 'no flag' });
  h.bridge.receive(draft('x'.repeat(maxDraftLength + 1)));
  h.bridge.receive({ type: 'aihub:mods', version: 1, text: 'other protocol', send: false });
  h.stores.models.set(twoModels);
  assert.equal(h.posted[1].taken, null);
});
