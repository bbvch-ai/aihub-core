// Tells the AI Hub chat page how far Open WebUI has started, and carries text typed on its loading overlay into
// the chat. Both hand-offs go through stores Open WebUI reads when a new chat opens, never through its markup:
// `chat-input` in session storage is the draft it restores, and a `query` desktop event fills and sends a message.
export const chatMessageType = 'aihub:chat';
export const maxDraftLength = 20000;

export class ChatStartupBridge {
  #stores;
  #post;
  #storage;
  #draft = { text: '', send: false };
  #handedOff = false;
  #unsubscribe = null;

  constructor({ stores, post, storage }) {
    this.#stores = stores;
    this.#post = post;
    this.#storage = storage;
  }

  get capabilities() {
    return { prefill: true, send: typeof this.#stores.desktopEvent?.set === 'function' };
  }

  start() {
    this.#post({ type: `${chatMessageType}:started`, version: 1, capabilities: this.capabilities });
    let initial = true;
    let loadedDuringSubscribe = null;
    this.#unsubscribe = this.#stores.models.subscribe(models => {
      // A store calls back at once with its current value: the empty list Open WebUI starts with, not a result.
      const isInitialEmptyList = initial && Array.isArray(models) && models.length === 0;
      initial = false;
      if (isInitialEmptyList || this.#handedOff) return;
      if (this.#unsubscribe) this.#modelsLoaded(models);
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
    this.#unsubscribe?.();
    this.#unsubscribe = null;
  }

  #modelsLoaded(models) {
    this.#handedOff = true;
    this.dispose();
    const count = Array.isArray(models) ? models.length : 0;
    const taken = this.#handOver(count);
    this.#post({ type: `${chatMessageType}:models`, version: 1, count, taken });
  }

  // Runs before Open WebUI renders the chat: the layout sets the models, then mounts the page that reads both.
  #handOver(count) {
    const { text, send } = this.#draft;
    if (!text.trim()) return null;
    if (send && count > 0 && this.capabilities.send) {
      this.#stores.desktopEvent.set({ type: 'query', data: { query: text } });
      return { text, sent: true };
    }
    this.#storage.setItem('chat-input', JSON.stringify({ prompt: text }));
    return { text, sent: false };
  }
}
