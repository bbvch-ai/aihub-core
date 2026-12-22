export const chatMessageType = 'aihub:chat';
export const chatOpenedEventType = 'aihub:chat:opened';
// A chat that never opens, as on another page, must not keep the loading overlay up.
export const chatOpenedTimeoutMs = 10_000;

/**
 * Tells the embedding page how far the chat has started, so it can show a loading overlay until the chat is usable.
 *
 * `post` sends to the parent page. The messages and the parts of Open WebUI this relies on are described in the README.
 */
export class ChatStartupBridge {
  #stores;
  #post;
  #timers;
  #loaded = false;
  #unsubscribeModels = null;
  #stopWaitingForChat = null;
  #stopWaitingForConnection = null;

  constructor({ stores, post, timers = globalThis }) {
    this.#stores = stores;
    this.#post = post;
    this.#timers = timers;
  }

  start() {
    this.#post({ type: `${chatMessageType}:started`, version: 1 });
    let initial = true;
    let loadedDuringSubscribe = null;
    this.#unsubscribeModels = this.#stores.models.subscribe(models => {
      // A store calls back at once with its current value: the empty list Open WebUI starts with, not a result.
      const isInitialEmptyList = initial && Array.isArray(models) && models.length === 0;
      initial = false;
      if (isInitialEmptyList || this.#loaded) return;
      if (this.#unsubscribeModels) this.#modelsLoaded(models);
      else loadedDuringSubscribe = models;
    });
    if (loadedDuringSubscribe) this.#modelsLoaded(loadedDuringSubscribe);
  }

  dispose() {
    this.#unsubscribeModels?.();
    this.#unsubscribeModels = null;
    this.#stopWaitingForChat?.();
    this.#stopWaitingForConnection?.();
  }

  #modelsLoaded(models) {
    this.#loaded = true;
    this.#unsubscribeModels?.();
    this.#unsubscribeModels = null;
    const count = Array.isArray(models) ? models.length : 0;
    const pending = new Set(['chat', 'connection']);
    const settle = part => {
      pending.delete(part);
      if (pending.size === 0) this.#post({ type: `${chatMessageType}:models`, version: 1, count });
    };
    this.#onceChatOpens(() => settle('chat'));
    this.#onceConnected(() => settle('connection'));
  }

  // The models arrive seconds before the chat page is ready; reporting then uncovered an unfinished chat. Open WebUI
  // empties `desktopEvent` as the last step of opening a new chat, whatever the event's type.
  #onceChatOpens(report) {
    const store = this.#stores.desktopEvent;
    if (typeof store?.set !== 'function' || typeof store.subscribe !== 'function') {
      report();
      return;
    }
    store.set({ type: chatOpenedEventType });
    let unsubscribe = null;
    const stop = () => {
      this.#timers.clearTimeout(timer);
      unsubscribe?.();
      this.#stopWaitingForChat = null;
    };
    const finish = () => {
      stop();
      report();
    };
    const timer = this.#timers.setTimeout(finish, chatOpenedTimeoutMs);
    this.#stopWaitingForChat = stop;
    unsubscribe = store.subscribe(event => {
      if (event === null) finish();
    });
  }

  // Answers arrive over the socket and a message sent without it fails, so there is no time limit: the embedding page
  // turns a wait that never ends into its error.
  #onceConnected(report) {
    const store = this.#stores.socket;
    if (typeof store?.subscribe !== 'function') {
      report();
      return;
    }
    let socket = null;
    let unsubscribe = null;
    let stopped = false;
    const stop = () => {
      stopped = true;
      socket?.off('connect', finish);
      unsubscribe?.();
      this.#stopWaitingForConnection = null;
    };
    const finish = () => {
      stop();
      report();
    };
    this.#stopWaitingForConnection = stop;
    unsubscribe = store.subscribe(next => {
      if (stopped) return;
      socket?.off('connect', finish);
      socket = next;
      if (socket?.connected) finish();
      else socket?.on('connect', finish);
    });
    if (stopped) unsubscribe();
  }
}
