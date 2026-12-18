// The icon Open WebUI's empty chat shows next to the assistant's name, as a small PNG data URL. The chat page keeps it
// with the name and shows it on its next overlay; it cannot load the image itself, because Open WebUI serves it only
// to a signed-in session, which the overlay often comes before.
export const assistantIconSize = 80;
export const maxAssistantIconLength = 64_000;
const iconTimeoutMs = 5000;
// Where Open WebUI's empty chat falls back to when the assistant's image does not load.
const fallbackIconPath = '/favicon.png';

export class ChatAssistantIcon {
  static async load(modelId, locale) {
    const query = new URLSearchParams({ id: modelId, lang: locale ?? '' });
    for (const path of [`/api/v1/models/model/profile/image?${query}`, fallbackIconPath]) {
      try {
        const icon = await ChatAssistantIcon.#encode(path);
        if (icon) return icon;
      } catch (error) {
        console.warn('[AI Hub chat] assistant icon', path, error);
      }
    }
    return null;
  }

  static async #encode(path) {
    const response = await fetch(path, { credentials: 'same-origin', signal: AbortSignal.timeout(iconTimeoutMs) });
    if (!response.ok) return null;
    const url = URL.createObjectURL(await response.blob());
    try {
      const image = new Image();
      image.src = url;
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = assistantIconSize;
      canvas.height = assistantIconSize;
      canvas.getContext('2d').drawImage(image, 0, 0, assistantIconSize, assistantIconSize);
      const icon = canvas.toDataURL('image/png');
      return icon.length <= maxAssistantIconLength ? icon : null;
    } finally {
      URL.revokeObjectURL(url);
    }
  }
}
