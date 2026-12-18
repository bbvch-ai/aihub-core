import { parseChatAssistant } from '@core/composables/chat/useChatStartup'

import type { ChatAssistant } from '@core/composables/chat/useChatStartup'
import type { Ref } from 'vue'

const storageKey = (sub: string, tenantId: string) => `aihub_chat_assistant:${sub}:${tenantId}`

/**
 * The assistant the user's last chat opened with in this tenant, so the startup overlay can show the heading the chat
 * will show instead of a greeting it then replaces. Each tenant has its own assistants, hence one entry per tenant.
 */
export const useRememberedChatAssistant = (userSub: Ref<string | null>, tenantId: Ref<string | null | undefined>) => {
  const key = computed(() => userSub.value && tenantId.value ? storageKey(userSub.value, tenantId.value) : null)
  const assistant = ref<ChatAssistant | null>(null)

  watch(key, (current: string | null) => {
    const stored = current ? localStorage.getItem(current) : null
    assistant.value = stored ? parseChatAssistant(JSON.parse(stored)) : null
  }, { immediate: true })

  const remember = (shown: ChatAssistant | null) => {
    if (!key.value) return
    if (shown) localStorage.setItem(key.value, JSON.stringify(shown))
    else localStorage.removeItem(key.value)
  }

  return { assistant: readonly(assistant), remember }
}
