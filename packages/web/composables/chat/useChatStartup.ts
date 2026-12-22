import { useEventListener, useTimeoutFn } from '@vueuse/core'

import type { MaybeRefOrGetter, Ref } from 'vue'

/** What the overlay waits for, in order; `ready` checks off the last step and then hides it. */
export const CHAT_STARTUP_STEPS = ['session', 'chat', 'assistants', 'ready'] as const
export type ChatStartupStep = typeof CHAT_STARTUP_STEPS[number]

const CHAT_MESSAGE_TYPE = 'aihub:chat'
// Nothing is said for the first moments, so a fast start shows no text flashing by.
const TEXT_DELAY_MS = 300
// The first sign-in also creates the user's account and access in Open WebUI, which takes longer.
const SLOW_AFTER_MS = { usual: 10_000, firstLogin: 20_000 }
const FAILED_AFTER_MS = { usual: 60_000, firstLogin: 90_000 }
// A page that loaded but never reports the chat starting is a login form or an error page, not a slow chat. Open WebUI's
// host script gives up on its own configuration after 15 s, so a slow but healthy start may take that long.
const STUCK_AFTER_LOAD_MS = 16_000
// Long enough to see the last step checked off before the chat takes over.
const COMPLETED_FOR_MS = 500

/**
 * Follows the Open WebUI iframe from the page's render to a usable chat, through
 * the `aihub:chat` messages its host script posts (see the mods README). Every
 * step comes from a signal, never from elapsed time; only the slow notice and
 * the error are timed.
 */
export const useChatStartup = (iframe: Ref<HTMLIFrameElement | null>, webuiOrigin: string, firstLogin: Ref<boolean>) => {
  const sessionChecked = ref(false)
  const started = ref(false)
  const assistantCount = ref<number | null>(null)
  const iframeLoaded = ref(false)
  const showText = ref(false)
  const slow = ref(false)
  const overdue = ref(false)
  const stuck = ref(false)
  const completed = ref(false)
  const dismissed = ref(false)

  const step = computed<ChatStartupStep>(() => {
    if (assistantCount.value !== null) return 'ready'
    if (started.value) return 'assistants'
    return sessionChecked.value ? 'chat' : 'session'
  })
  const failed = computed(() => step.value !== 'ready' && (overdue.value || stuck.value))
  const visible = computed(() => !completed.value && !dismissed.value)

  const raiseAfter = (flag: Ref<boolean>, delay: MaybeRefOrGetter<number>) =>
    useTimeoutFn(() => {
      flag.value = true
    }, delay, { immediate: false })
  const textTimer = raiseAfter(showText, TEXT_DELAY_MS)
  const slowTimer = raiseAfter(slow, () => firstLogin.value ? SLOW_AFTER_MS.firstLogin : SLOW_AFTER_MS.usual)
  const failTimer = raiseAfter(overdue, () => firstLogin.value ? FAILED_AFTER_MS.firstLogin : FAILED_AFTER_MS.usual)
  const stuckTimer = raiseAfter(stuck, STUCK_AFTER_LOAD_MS)
  const completedTimer = raiseAfter(completed, COMPLETED_FOR_MS)

  const begin = () => {
    started.value = false
    assistantCount.value = null
    iframeLoaded.value = false
    slow.value = false
    overdue.value = false
    stuck.value = false
    completed.value = false
    dismissed.value = false
    showText.value = false
    stuckTimer.stop()
    completedTimer.stop()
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
    }
    else if (data.type === `${CHAT_MESSAGE_TYPE}:models` && typeof data.count === 'number') {
      assistantCount.value = data.count
    }
  })

  watch(step, (current: ChatStartupStep) => {
    performance.mark(`aihub:chat:${current}`)
    if (current === 'ready') {
      for (const timer of [textTimer, slowTimer, failTimer, stuckTimer]) timer.stop()
      completedTimer.start()
    }
  })
  watch([iframeLoaded, sessionChecked, started], ([loaded, checked, isStarted]: boolean[]) => {
    if (loaded && checked && !isStarted && !failed.value) stuckTimer.start()
    if (isStarted) {
      stuckTimer.stop()
      stuck.value = false
    }
  })
  // The stored user is read after the timers start; a first login then gets its longer limits.
  watch(firstLogin, (isFirst: boolean) => {
    if (!isFirst || step.value === 'ready' || overdue.value) return
    if (!slow.value) slowTimer.start()
    failTimer.start()
  })

  onMounted(begin)

  return {
    step,
    visible,
    showText,
    slow,
    failed,
    sessionChecked,
    assistantCount,
    restart: begin,
    iframeLoaded: () => {
      iframeLoaded.value = true
    },
    dismiss: () => {
      dismissed.value = true
    },
  }
}
