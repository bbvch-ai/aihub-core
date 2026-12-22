import assert from 'node:assert/strict';
import test from 'node:test';
import { ChatStartupBridge, chatOpenedEventType, chatOpenedTimeoutMs } from '../chat_startup.mjs';

// A store with Svelte's contract: subscribe calls back at once with the current value, set notifies every listener.
function store(value) {
  const listeners = new Set();
  const values = [];
  return {
    set(next) { value = next; values.push(next); listeners.forEach(listener => listener(value)); },
    subscribe(listener) { listeners.add(listener); listener(value); return () => listeners.delete(listener); },
    get listenerCount() { return listeners.size; },
    get values() { return values; }
  };
}

function fakeTimers() {
  const pending = new Map();
  let nextId = 1;
  return {
    setTimeout(callback, delay) { pending.set(nextId, { callback, delay }); return nextId++; },
    clearTimeout(id) { pending.delete(id); },
    fire() { const entries = [...pending.values()]; pending.clear(); entries.forEach(({ callback }) => callback()); },
    get delays() { return [...pending.values()].map(({ delay }) => delay); }
  };
}

function harness({ models = [], withDesktopEvent = true } = {}) {
  const posted = [];
  const timers = fakeTimers();
  const stores = { models: store(models) };
  if (withDesktopEvent) stores.desktopEvent = store(null);
  const bridge = new ChatStartupBridge({ stores, timers, post: message => posted.push(message) });
  const sentEvents = () => (stores.desktopEvent?.values ?? []).filter(event => event !== null);
  return { bridge, stores, timers, posted, sentEvents };
}

// What Open WebUI's new chat does as its last step.
const openChat = h => h.stores.desktopEvent.set(null);
const twoModels = [{ id: 'a' }, { id: 'b' }];
const opened = { type: chatOpenedEventType };

test('reports the start', () => {
  const h = harness();
  h.bridge.start();
  assert.deepEqual(h.posted, [{ type: 'aihub:chat:started', version: 1 }]);
});

test('waits for the loaded model list instead of the empty list it starts with', () => {
  const h = harness();
  h.bridge.start();
  assert.equal(h.posted.length, 1);
  h.stores.models.set(twoModels);
  openChat(h);
  assert.deepEqual(h.posted[1], {
    type: 'aihub:chat:models', version: 1, count: 2
  });
});

test('reports the models only once the new chat has opened', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set(twoModels);
  assert.equal(h.posted.length, 1);
  assert.deepEqual(h.sentEvents(), [opened]);
  openChat(h);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.equal(h.stores.desktopEvent.listenerCount, 0);
  assert.deepEqual(h.timers.delays, []);
});

test('reports the models after a while when no new chat opens', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set(twoModels);
  assert.deepEqual(h.timers.delays, [chatOpenedTimeoutMs]);
  h.timers.fire();
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.equal(h.stores.desktopEvent.listenerCount, 0);
  openChat(h);
  assert.equal(h.posted.length, 2);
});

test('reports at once when Open WebUI has no desktop event store', () => {
  const h = harness({ withDesktopEvent: false });
  h.bridge.start();
  h.stores.models.set(twoModels);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.deepEqual(h.timers.delays, []);
});

test('reports nothing once disposed while waiting for the chat', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set(twoModels);
  h.bridge.dispose();
  openChat(h);
  h.timers.fire();
  assert.equal(h.posted.length, 1);
  assert.equal(h.stores.desktopEvent.listenerCount, 0);
});

test('reports a loaded empty list, which a user without assistants gets', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set([]);
  openChat(h);
  assert.equal(h.posted[1].count, 0);
});

test('reports once the chat opens when the models were already loaded', () => {
  const h = harness({ models: twoModels });
  h.bridge.start();
  openChat(h);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
});

test('reports the models once and stops listening', () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set(twoModels);
  h.stores.models.set([{ id: 'c' }]);
  openChat(h);
  assert.equal(h.posted.length, 2);
  assert.equal(h.stores.models.listenerCount, 0);
  assert.deepEqual(h.sentEvents(), [opened]);
});
