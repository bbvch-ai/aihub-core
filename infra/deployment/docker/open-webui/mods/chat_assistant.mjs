// The assistant a new Open WebUI chat opens with, as its empty chat names and describes it. The AI Hub chat page keeps
// it, so its loading overlay can show the same heading next time instead of a greeting that the chat then replaces.
// Mirrors Open WebUI's `resolveDefaultModelIds` and `resolveLocalizedModel{Name,Description}`.
export const maxAssistantNameLength = 200;
export const maxAssistantDescriptionLength = 500;

export class ChatAssistant {
  static of({ models, settings, config }, locale) {
    const model = ChatAssistant.#defaultModel(models, settings, config);
    if (!model) return null;
    const meta = model.info?.meta ?? model.meta;
    const name = ChatAssistant.#localized(model.name ?? model.info?.name ?? model.id, meta?.i18n, locale, 'name');
    const description = config?.license_metadata?.chat_placeholder_description
      || ChatAssistant.#localized(meta?.description, meta?.i18n, locale, 'description');
    if (!ChatAssistant.#present(name)) return null;
    return {
      id: model.id,
      name: name.slice(0, maxAssistantNameLength),
      description: ChatAssistant.#present(description) ? description.slice(0, maxAssistantDescriptionLength) : null
    };
  }

  static #defaultModel(models, settings, config) {
    if (!Array.isArray(models)) return null;
    const available = models.filter(model => !model?.info?.meta?.hidden);
    const preferences = [settings?.models, config?.default_models?.split(',')];
    for (const preference of preferences) {
      const model = (preference ?? []).map(id => available.find(candidate => candidate.id === id)).find(Boolean);
      if (model) return model;
    }
    return available[0] ?? null;
  }

  static #localized(fallback, i18n, locale, key) {
    for (const candidate of ChatAssistant.#localeCandidates(locale)) {
      const value = i18n?.[candidate]?.[key];
      if (ChatAssistant.#present(value)) return value;
    }
    return fallback ?? '';
  }

  static #localeCandidates(locale) {
    const normalized = typeof locale === 'string' ? locale.trim() : '';
    if (!normalized) return [];
    const base = normalized.split('-')[0];
    return base && base !== normalized ? [normalized, base] : [normalized];
  }

  static #present(value) {
    return typeof value === 'string' && value.trim() !== '';
  }
}
