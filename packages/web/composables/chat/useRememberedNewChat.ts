import { parseChatShown } from '@core/composables/chat/useChatStartup'

import type { ChatShown } from '@core/composables/chat/useChatStartup'
import type { Ref } from 'vue'

const storageKey = (sub: string, tenantId: string) => `aihub_new_chat:${sub}:${tenantId}`

/**
 * What the user's last new chat showed in this tenant (its assistant, the line under its input), so the startup overlay
 * can show the same instead of placeholders the chat then replaces. Each tenant has its own assistants, hence one entry
 * per tenant.
 */
export const useRememberedNewChat = (userSub: Ref<string | null>, tenantId: Ref<string | null | undefined>) => {
  const key = computed(() => userSub.value && tenantId.value ? storageKey(userSub.value, tenantId.value) : null)
  const shown = ref<ChatShown | null>(null)

  watch(key, (current: string | null) => {
    const stored = current ? localStorage.getItem(current) : null
    shown.value = stored ? parseChatShown(JSON.parse(stored)) : null
  }, { immediate: true })

  const remember = (latest: ChatShown) => {
    if (key.value) localStorage.setItem(key.value, JSON.stringify(latest))
  }

  return { shown: readonly(shown), remember }
}
