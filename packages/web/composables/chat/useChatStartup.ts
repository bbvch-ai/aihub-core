import { useEventListener, useTimeoutFn, watchDebounced } from '@vueuse/core'

import type { MaybeRefOrGetter, Ref } from 'vue'

/** What the overlay waits for, in order; `ready` hides it. */
export const CHAT_STARTUP_STEPS = ['session', 'chat', 'assistants', 'ready'] as const
export type ChatStartupStep = typeof CHAT_STARTUP_STEPS[number]

const CHAT_MESSAGE_TYPE = 'aihub:chat'
// Nothing is said for the first moments, so a fast start shows no text flashing by.
const TEXT_DELAY_MS = 300
// The first sign-in also creates the user's account and access in Open WebUI, which takes longer.
const SLOW_AFTER_MS = { usual: 10_000, firstLogin: 20_000 }
const FAILED_AFTER_MS = { usual: 60_000, firstLogin: 90_000 }
// A page that loaded but never reports the chat starting is a login form or an error page, not a slow chat.
const STUCK_AFTER_LOAD_MS = 8_000
const DRAFT_DEBOUNCE_MS = 100
// Open WebUI's host script refuses longer drafts.
export const CHAT_DRAFT_MAX_LENGTH = 20_000

// Open WebUI's host script cuts the assistant's texts to these lengths and sends no larger icon.
const ASSISTANT_NAME_MAX_LENGTH = 200
const ASSISTANT_DESCRIPTION_MAX_LENGTH = 500
const ASSISTANT_ICON_MAX_LENGTH = 64_000
const FOOTER_MAX_LENGTH = 300
// Only a PNG the host script drew, so the icon can never be a page or a script.
const ASSISTANT_ICON_PATTERN = /^data:image\/png;base64,[A-Za-z0-9+/]+=*$/

/** The assistant a new chat opens with, as Open WebUI's empty chat names, describes and shows it. */
export interface ChatAssistant { name: string, description: string | null, icon: string | null }

export interface ChatModelsMessage {
  count: number
  taken: { text: string, sent: boolean } | null
}

/** What a new chat shows besides the conversation: its assistant and the line under its input once that holds text. */
export interface ChatShown { assistant: ChatAssistant | null, footer: string | null }

/** The assistant named in a message from Open WebUI or in storage, or null for anything else. */
const parseChatAssistant = (value: unknown): ChatAssistant | null => {
  if (typeof value !== 'object' || value === null) return null
  const { name, description, icon } = value as Record<string, unknown>
  if (typeof name !== 'string' || !name.trim() || name.length > ASSISTANT_NAME_MAX_LENGTH) return null
  const validDescription = typeof description === 'string' && description.trim() !== ''
    && description.length <= ASSISTANT_DESCRIPTION_MAX_LENGTH
  const validIcon = typeof icon === 'string' && icon.length <= ASSISTANT_ICON_MAX_LENGTH && ASSISTANT_ICON_PATTERN.test(icon)
  return { name, description: validDescription ? description : null, icon: validIcon ? icon : null }
}

/** What a message from Open WebUI or storage says a new chat shows, keeping only the parts that are valid. */
export const parseChatShown = (value: unknown): ChatShown => {
  const { assistant, footer } = typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
  const validFooter = typeof footer === 'string' && footer.trim() !== '' && footer.length <= FOOTER_MAX_LENGTH
  return { assistant: parseChatAssistant(assistant), footer: validFooter ? footer : null }
}

/**
 * Follows the Open WebUI iframe from the page's render to a usable chat, through
 * the `aihub:chat` messages its host script posts (see the mods README), and
 * hands it what the user typed meanwhile. Every step comes from a signal, never
 * from elapsed time; only the slow notice and the error are timed.
 */
export const useChatStartup = (iframe: Ref<HTMLIFrameElement | null>, webuiOrigin: string, firstLogin: Ref<boolean>) => {
  const sessionChecked = ref(false)
  const started = ref(false)
  const sendSupported = ref(false)
  const models = ref<ChatModelsMessage | null>(null)
  const shown = ref<ChatShown | null>(null)
  const iframeLoaded = ref(false)
  const showText = ref(false)
  const slow = ref(false)
  const failed = ref(false)
  const dismissed = ref(false)
  const draft = ref('')
  const queued = ref(false)

  const step = computed<ChatStartupStep>(() => {
    if (models.value) return 'ready'
    if (started.value) return 'assistants'
    return sessionChecked.value ? 'chat' : 'session'
  })
  const visible = computed(() => step.value !== 'ready' && !dismissed.value)

  const raiseAfter = (flag: Ref<boolean>, delay: MaybeRefOrGetter<number>) =>
    useTimeoutFn(() => {
      flag.value = true
    }, delay, { immediate: false })
  const textTimer = raiseAfter(showText, TEXT_DELAY_MS)
  const slowTimer = raiseAfter(slow, () => firstLogin.value ? SLOW_AFTER_MS.firstLogin : SLOW_AFTER_MS.usual)
  const failTimer = raiseAfter(failed, () => firstLogin.value ? FAILED_AFTER_MS.firstLogin : FAILED_AFTER_MS.usual)
  const stuckTimer = raiseAfter(failed, STUCK_AFTER_LOAD_MS)

  const sendDraft = () => {
    if (!started.value || models.value) return
    const message = { type: `${CHAT_MESSAGE_TYPE}:draft`, version: 1, text: draft.value, send: queued.value }
    iframe.value?.contentWindow?.postMessage(message, webuiOrigin)
  }

  const begin = () => {
    started.value = false
    models.value = null
    iframeLoaded.value = false
    slow.value = false
    failed.value = false
    dismissed.value = false
    showText.value = false
    stuckTimer.stop()
    textTimer.start()
    slowTimer.start()
    failTimer.start()
    performance.mark('aihub:chat:session')
    void backgroundSessionCheck().then(() => {
      sessionChecked.value = true
    })
  }

  useEventListener(globalThis, 'message', (event: MessageEvent) => {
    if (event.origin !== webuiOrigin || !iframe.value || event.source !== iframe.value.contentWindow) return
    const data = event.data
    if (data?.version !== 1) return
    if (data.type === `${CHAT_MESSAGE_TYPE}:started`) {
      started.value = true
      sendSupported.value = data.capabilities?.send === true
      sendDraft()
    }
    else if (data.type === `${CHAT_MESSAGE_TYPE}:models` && typeof data.count === 'number') {
      models.value = { count: data.count, taken: data.taken ?? null }
    }
    else if (data.type === `${CHAT_MESSAGE_TYPE}:shown`) {
      shown.value = parseChatShown(data)
    }
  })

  watch(step, (current: ChatStartupStep) => {
    performance.mark(`aihub:chat:${current}`)
    if (current === 'ready') {
      for (const timer of [textTimer, slowTimer, failTimer, stuckTimer]) timer.stop()
    }
  })
  watch([iframeLoaded, sessionChecked, started], ([loaded, checked, isStarted]: boolean[]) => {
    if (loaded && checked && !isStarted && !failed.value) stuckTimer.start()
    if (isStarted) stuckTimer.stop()
  })
  // The stored user is read after the timers start; a first login then gets its longer limits.
  watch(firstLogin, (isFirst: boolean) => {
    if (!isFirst || step.value === 'ready' || failed.value) return
    if (!slow.value) slowTimer.start()
    failTimer.start()
  })
  watchDebounced(draft, sendDraft, { debounce: DRAFT_DEBOUNCE_MS })
  // Queueing and cancelling go out at once: a debounced flag could reach Open WebUI after it took the draft.
  watch(queued, sendDraft)

  const queue = () => {
    if (draft.value.trim()) queued.value = true
  }

  const cancel = () => {
    queued.value = false
  }

  onMounted(begin)

  return {
    step,
    visible,
    showText,
    slow,
    failed,
    started,
    sessionChecked,
    sendSupported,
    models,
    shown,
    draft,
    queued,
    queue,
    cancel,
    restart: begin,
    iframeLoaded: () => {
      iframeLoaded.value = true
    },
    dismiss: () => {
      dismissed.value = true
    },
  }
}
