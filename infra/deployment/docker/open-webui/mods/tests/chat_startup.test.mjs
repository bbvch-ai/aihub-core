import assert from 'node:assert/strict';
import test from 'node:test';
import { ChatStartupBridge, chatOpenedEventType, chatOpenedTimeoutMs, maxDraftLength } from '../chat_startup.mjs';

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

function harness({ models = [], withDesktopEvent = true, withChatId = true, settings, config, locale = null, loadIcon, webuiName } = {}) {
  const posted = [];
  const saved = new Map();
  const timers = fakeTimers();
  const stores = { models: store(models) };
  if (withDesktopEvent) stores.desktopEvent = store(null);
  if (withChatId) stores.chatId = store('');
  if (settings) stores.settings = store(settings);
  if (config) stores.config = store(config);
  if (webuiName) stores.WEBUI_NAME = store(webuiName);
  const bridge = new ChatStartupBridge({
    stores, timers, locale: () => locale, loadIcon, version: '0.12.5', post: message => posted.push(message), storage: { setItem: (key, value) => saved.set(key, value) }
  });
  const sentEvents = () => (stores.desktopEvent?.values ?? []).filter(event => event !== null);
  return { bridge, stores, timers, posted, saved, sentEvents };
}

// What Open WebUI's new chat does once it has restored the draft and taken any query.
const openChat = h => h.stores.desktopEvent.set(null);
// What Open WebUI does once a sent message has made a chat.
const createChat = h => h.stores.chatId.set('chat-1');
const draft = (text, send = false) => ({ type: 'aihub:chat:draft', version: 1, text, send });
const twoModels = [{ id: 'a' }, { id: 'b' }];
const opened = { type: chatOpenedEventType };
// What the chat shows goes out after the icon has loaded, which takes the bridge at least one more turn.
const shownMessage = async h => {
  await new Promise(resolve => setImmediate(resolve));
  return h.posted.find(message => message.type === 'aihub:chat:shown');
};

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
  openChat(h);
  assert.deepEqual(h.posted[1], {
    type: 'aihub:chat:models', version: 1, count: 2, taken: null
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

test('leaves typed text as the draft Open WebUI restores', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer'));
  h.stores.models.set(twoModels);
  openChat(h);
  assert.deepEqual(JSON.parse(h.saved.get('chat-input')), { prompt: 'Summarise the offer' });
  assert.deepEqual(h.posted[1].taken, { text: 'Summarise the offer', sent: false });
  assert.deepEqual(h.sentEvents(), [opened]);
});

test('sends a queued message through Open WebUI\'s own query event', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer', true));
  h.stores.models.set(twoModels);
  assert.deepEqual(h.sentEvents(), [{ type: 'query', data: { query: 'Summarise the offer' } }]);
  assert.equal(h.saved.size, 0);
  assert.equal(h.posted.length, 1);
  openChat(h);
  createChat(h);
  assert.deepEqual(h.posted[1].taken, { text: 'Summarise the offer', sent: true });
});

test('keeps the overlay over a sent message until it has made a chat', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer', true));
  h.stores.models.set(twoModels);
  openChat(h);
  assert.equal(h.posted.length, 1);
  createChat(h);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.equal(h.stores.chatId.listenerCount, 0);
  assert.equal(h.stores.desktopEvent.listenerCount, 0);
  assert.deepEqual(h.timers.delays, []);
});

test('does not wait for a chat when only a draft was handed over', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer'));
  h.stores.models.set(twoModels);
  openChat(h);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.equal(h.stores.chatId.listenerCount, 0);
});

test('reports a sent message once the chat opens when Open WebUI has no chat id store', () => {
  const h = harness({ withChatId: false });
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer', true));
  h.stores.models.set(twoModels);
  openChat(h);
  assert.equal(h.posted[1].type, 'aihub:chat:models');
});

test('reports a sent message after a while when no chat is made', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Summarise the offer', true));
  h.stores.models.set(twoModels);
  openChat(h);
  h.timers.fire();
  assert.equal(h.posted[1].type, 'aihub:chat:models');
  assert.equal(h.stores.chatId.listenerCount, 0);
  createChat(h);
  assert.equal(h.posted.length, 2);
});

test('keeps a queued message as a draft when there is no assistant to send it to', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('Hello', true));
  h.stores.models.set([]);
  openChat(h);
  assert.deepEqual(h.sentEvents(), [opened]);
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
  openChat(h);
  assert.equal(JSON.parse(h.saved.get('chat-input')).prompt, 'second');
});

test('hands over nothing for blank text', () => {
  const h = harness();
  h.bridge.start();
  h.bridge.receive(draft('   ', true));
  h.stores.models.set(twoModels);
  openChat(h);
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
  openChat(h);
  assert.equal(h.posted[1].taken, null);
});

test('names the assistant the new chat opens with, read when the chat has opened', async () => {
  const models = [{ id: 'a', name: 'Alpha' }, { id: 'b', name: 'Beta', info: { meta: { description: 'Knows B' } } }];
  const h = harness({ models, settings: {}, config: { default_models: 'b' } });
  h.bridge.start();
  h.stores.settings.set({ models: ['b'] });
  openChat(h);
  assert.deepEqual(await shownMessage(h), {
    type: 'aihub:chat:shown', version: 1, assistant: { name: 'Beta', description: 'Knows B', icon: null }, footer: null
  });
});

test('names the assistant in Open WebUI\'s language', async () => {
  const models = [{ id: 'a', name: 'Alpha', info: { meta: { i18n: { de: { name: 'Alfa' } } } } }];
  const h = harness({ models, locale: 'de-CH' });
  h.bridge.start();
  openChat(h);
  assert.equal((await shownMessage(h)).assistant.name, 'Alfa');
});

test('names no assistant when there is none', async () => {
  const h = harness();
  h.bridge.start();
  h.stores.models.set([]);
  openChat(h);
  assert.equal((await shownMessage(h)).assistant, null);
});

test('sends the icon Open WebUI shows for the assistant, in its language', async () => {
  const loaded = [];
  const loadIcon = async (modelId, locale) => { loaded.push([modelId, locale]); return 'data:image/png;base64,AAAA'; };
  const h = harness({ models: twoModels, locale: 'de', loadIcon });
  h.bridge.start();
  openChat(h);
  assert.equal((await shownMessage(h)).assistant.icon, 'data:image/png;base64,AAAA');
  assert.deepEqual(loaded, [['a', 'de']]);
});

test('names the line under the input the way Open WebUI writes it', async () => {
  const h = harness({ models: twoModels, webuiName: 'Swiss AI-Hub (Open WebUI)' });
  h.bridge.start();
  openChat(h);
  assert.equal((await shownMessage(h)).footer, 'Swiss AI-Hub (Open WebUI) ‧ v0.12.5');
});

test('reports the models without waiting for the icon', () => {
  const h = harness({ models: twoModels, loadIcon: () => new Promise(() => {}) });
  h.bridge.start();
  openChat(h);
  assert.deepEqual(h.posted.map(message => message.type), ['aihub:chat:started', 'aihub:chat:models']);
});

test('sends nothing more once disposed while the icon loads', async () => {
  let finishIcon;
  const h = harness({ models: twoModels, loadIcon: () => new Promise(resolve => { finishIcon = resolve; }) });
  h.bridge.start();
  openChat(h);
  h.bridge.dispose();
  finishIcon('data:image/png;base64,AAAA');
  assert.equal(await shownMessage(h), undefined);
});
