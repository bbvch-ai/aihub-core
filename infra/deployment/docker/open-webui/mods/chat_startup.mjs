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
  #stopWaiting = null;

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
    this.#stopWaiting?.();
  }

  #modelsLoaded(models) {
    this.#loaded = true;
    this.#unsubscribeModels?.();
    this.#unsubscribeModels = null;
    const count = Array.isArray(models) ? models.length : 0;
    this.#onceChatOpens(() => this.#post({ type: `${chatMessageType}:models`, version: 1, count }));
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
      this.#stopWaiting = null;
    };
    const finish = () => {
      stop();
      report();
    };
    const timer = this.#timers.setTimeout(finish, chatOpenedTimeoutMs);
    this.#stopWaiting = stop;
    unsubscribe = store.subscribe(event => {
      if (event === null) finish();
    });
  }
}
