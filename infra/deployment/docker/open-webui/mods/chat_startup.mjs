// Tells the AI Hub chat page how far Open WebUI has started, and carries text typed on its loading overlay into
// the chat. Both hand-offs go through stores Open WebUI reads when a new chat opens, never through its markup:
// `chat-input` in session storage is the draft it restores, and a `query` desktop event fills and sends a message.
import { ChatAssistant } from './chat_assistant.mjs';

export const chatMessageType = 'aihub:chat';
export const maxDraftLength = 20000;
// Open WebUI's new chat empties `desktopEvent` once it has restored the draft and taken a query. It empties an event of
// a type it does not know the same way, so the bridge sets one of those when it has nothing to send.
export const chatOpenedEventType = 'aihub:chat:opened';
// Open WebUI showing another page than a new chat never empties the event, so the overlay gives way after this long.
export const chatOpenedTimeoutMs = 10_000;

export class ChatStartupBridge {
  #stores;
  #post;
  #storage;
  #timers;
  #locale;
  #loadIcon;
  #version;
  #disposed = false;
  #draft = { text: '', send: false };
  #handedOff = false;
  #unsubscribeModels = null;
  #stopWaiting = null;

  constructor({
    stores, post, storage, timers = globalThis, locale = () => null, loadIcon = async () => null, version = ''
  }) {
    this.#stores = stores;
    this.#post = post;
    this.#storage = storage;
    this.#timers = timers;
    this.#locale = locale;
    this.#loadIcon = loadIcon;
    this.#version = version;
  }

  get capabilities() {
    return { prefill: true, send: this.#desktopEvent !== null };
  }

  get #desktopEvent() {
    const store = this.#stores.desktopEvent;
    return typeof store?.set === 'function' && typeof store.subscribe === 'function' ? store : null;
  }

  start() {
    this.#post({ type: `${chatMessageType}:started`, version: 1, capabilities: this.capabilities });
    let initial = true;
    let loadedDuringSubscribe = null;
    this.#unsubscribeModels = this.#stores.models.subscribe(models => {
      // A store calls back at once with its current value: the empty list Open WebUI starts with, not a result.
      const isInitialEmptyList = initial && Array.isArray(models) && models.length === 0;
      initial = false;
      if (isInitialEmptyList || this.#handedOff) return;
      if (this.#unsubscribeModels) this.#modelsLoaded(models);
      else loadedDuringSubscribe = models;
    });
    if (loadedDuringSubscribe) this.#modelsLoaded(loadedDuringSubscribe);
  }

  receive(data) {
    if (this.#handedOff || data?.type !== `${chatMessageType}:draft` || data.version !== 1) return;
    if (typeof data.text !== 'string' || data.text.length > maxDraftLength || typeof data.send !== 'boolean') return;
    this.#draft = { text: data.text, send: data.send };
  }

  dispose() {
    this.#disposed = true;
    this.#unsubscribeModels?.();
    this.#unsubscribeModels = null;
    this.#stopWaiting?.();
  }

  #modelsLoaded(models) {
    this.#handedOff = true;
    this.#unsubscribeModels?.();
    this.#unsubscribeModels = null;
    const count = Array.isArray(models) ? models.length : 0;
    const taken = this.#handOver(count);
    const report = () => {
      this.#post({ type: `${chatMessageType}:models`, version: 1, count, taken });
      void this.#reportShown();
    };
    if (this.#desktopEvent) this.#reportOnceChatOpens(report, taken?.sent === true);
    else report();
  }

  // What the new chat shows, for the chat page's next overlay only, so the icon may take its time without holding up
  // this one. Read once the chat opened, when the user's settings and the configuration are loaded too.
  async #reportShown() {
    const { models, settings, config, WEBUI_NAME } = this.#stores;
    const current = ChatStartupBridge.#current;
    const shown = ChatAssistant.of(
      { models: current(models), settings: current(settings), config: current(config) }, this.#locale()
    );
    const name = current(WEBUI_NAME);
    // The line Open WebUI's empty chat shows under the input once it holds text.
    const footer = typeof name === 'string' && name.trim() !== '' ? `${name} ‧ v${this.#version}` : null;
    const icon = shown ? await this.#loadIcon(shown.id, this.#locale()) : null;
    if (this.#disposed) return;
    const assistant = shown && { name: shown.name, description: shown.description, icon };
    this.#post({ type: `${chatMessageType}:shown`, version: 1, assistant, footer });
  }

  static #current(store) {
    let value;
    store?.subscribe?.(next => { value = next; })?.();
    return value;
  }

  // Runs before Open WebUI renders the chat: the layout sets the models, then mounts the page that reads both.
  #handOver(count) {
    const { text, send } = this.#draft;
    const hasText = text.trim() !== '';
    if (hasText && send && count > 0 && this.#desktopEvent) {
      this.#desktopEvent.set({ type: 'query', data: { query: text } });
      return { text, sent: true };
    }
    this.#desktopEvent?.set({ type: chatOpenedEventType });
    if (!hasText) return null;
    this.#storage.setItem('chat-input', JSON.stringify({ prompt: text }));
    return { text, sent: false };
  }

  // The models arrive seconds before the chat page is ready; reporting then showed an empty chat in between. A sent
  // message is not in the chat when the event is taken either: Open WebUI asks the server for the user before it fills
  // the input, so the overlay waits until the message has made a chat, which `chatId` shows.
  #reportOnceChatOpens(report, sent) {
    let done = false;
    let unsubscribe = null;
    const stop = () => {
      done = true;
      this.#timers.clearTimeout(timer);
      unsubscribe?.();
      this.#stopWaiting = null;
    };
    const finish = () => {
      if (done) return;
      stop();
      report();
    };
    // A store calls back during subscribe, before its unsubscribe exists, so a value already reached is acted on after.
    const waitFor = (store, reached, then) => {
      let hit = false;
      let subscribed = false;
      const off = store.subscribe(value => {
        if (hit || done || !reached(value)) return;
        hit = true;
        if (subscribed) {
          off();
          then();
        }
      });
      subscribed = true;
      unsubscribe = off;
      if (hit) {
        off();
        then();
      }
    };
    const timer = this.#timers.setTimeout(finish, chatOpenedTimeoutMs);
    const chatId = this.#stores.chatId;
    const waitForChat = sent && typeof chatId?.subscribe === 'function'
      ? () => waitFor(chatId, id => typeof id === 'string' && id !== '', finish)
      : finish;
    waitFor(this.#desktopEvent, event => event === null, waitForChat);
    if (!done) this.#stopWaiting = stop;
  }
}
