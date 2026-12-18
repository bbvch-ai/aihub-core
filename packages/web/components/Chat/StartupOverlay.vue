<template>
  <!--
    Laid out like Open WebUI's empty chat (collapsed sidebar, centred column, 752px input box), with its colours rather
    than the brand's, so the switch to the real chat changes the content but moves nothing.
  -->
  <div
    class="absolute inset-0 z-10 flex bg-white text-[#262626] [container-type:inline-size] dark:bg-[#171717] dark:text-[#ececec]"
    :aria-busy="!failed"
  >
    <aside
      class="hidden w-[42px] shrink-0 flex-col justify-between border-e-[0.5px] border-[#f9f9f9] p-[4px] dark:border-[#262626]/30 [@container(min-width:768px)]:flex"
      aria-hidden="true"
    >
      <div class="flex flex-col">
        <span class="flex size-[34px] items-center justify-center">
          <span :class="['size-[20px] rounded-full', SKELETON]" />
        </span>
        <span class="mt-[4px] flex flex-col">
          <span
            v-for="index in RAIL_ICONS"
            :key="index"
            class="flex size-[32px] items-center justify-center"
          >
            <span :class="['size-[16px] rounded-[4px]', SKELETON]" />
          </span>
        </span>
      </div>
      <span class="flex size-[34px] items-center justify-center">
        <span :class="['size-[22px] rounded-full', SKELETON]" />
      </span>
    </aside>

    <main class="relative flex min-w-0 flex-1 flex-col [container-type:inline-size]">
      <div
        class="absolute right-[8px] top-[8px] flex gap-[12px]"
        aria-hidden="true"
      >
        <span
          v-for="index in NAVBAR_ICONS"
          :key="index"
          class="flex size-[24px] items-center justify-center"
        >
          <span :class="['size-[16px] rounded-[4px]', SKELETON]" />
        </span>
      </div>

      <!-- Open WebUI's scroll area starts 5px above its frame and is 6px taller, hence 21px rather than its 24px. -->
      <div class="flex min-h-0 flex-1 flex-col overflow-auto">
        <div class="flex h-full items-center">
          <div class="m-auto w-full max-w-[928px] translate-y-[21px] px-[4px] py-[96px] text-center [@container(min-width:672px)]:px-[80px]">
            <div class="flex w-full flex-col items-center">
              <div class="flex w-fit max-w-[576px] flex-row justify-center gap-[12px] px-[20px]">
                <span
                  :class="['mb-[2px] size-[40px] shrink-0 rounded-[16px]', SKELETON]"
                  aria-hidden="true"
                />
                <h1 class="m-0 flex items-center text-[24px] font-normal leading-[32px]">
                  <span
                    v-if="!showText && !shownAssistant"
                    :class="['h-[24px] w-[224px] rounded-[8px]', SKELETON]"
                  />
                  <span
                    v-else
                    class="line-clamp-1"
                  >{{ shownAssistant?.name ?? greeting }}</span>
                </h1>
              </div>

              <div class="mb-[8px] mt-[4px] flex min-h-[22px]">
                <p
                  v-if="subtitle"
                  class="m-0 mt-[2px] line-clamp-2 max-w-[576px] px-[8px] text-[14px] leading-[20px] text-[#676767] dark:text-[#9b9b9b]"
                >
                  {{ subtitle }}
                </p>
              </div>

              <div class="w-full max-w-screen-md py-[12px]">
                <div class="px-[8px]">
                  <div class="flex flex-col rounded-[24px] border border-[#ececec]/50 bg-white shadow-lg dark:border-[#262626]/50 dark:bg-[#9b9b9b]/5">
                    <label
                      for="chat-startup-draft"
                      class="sr-only"
                    >{{ t('chat.startup.message_label') }}</label>
                    <textarea
                      id="chat-startup-draft"
                      ref="draftInput"
                      v-model="draft"
                      rows="1"
                      :maxlength="CHAT_DRAFT_MAX_LENGTH"
                      :readonly="queued"
                      :placeholder="t('chat.startup.placeholder')"
                      class="mx-[14px] mt-[12px] block max-h-[210px] min-h-[26px] resize-none border-0 bg-transparent p-0 text-left text-[15px] leading-[26px] text-inherit outline-none [field-sizing:content] placeholder:text-[#9b9b9b] dark:placeholder:text-[#676767]"
                      @keydown.enter.exact="onEnter"
                    />
                    <div class="my-[8px] flex h-[30px] items-center justify-between gap-[12px] px-[8px]">
                      <div class="flex min-w-0 items-center gap-[8px]">
                        <span
                          class="flex size-[30px] shrink-0 items-center justify-center text-[#b4b4b4] dark:text-[#676767]"
                          aria-hidden="true"
                        >
                          <i class="pi pi-plus text-[16px]" />
                        </span>
                        <template v-if="queued">
                          <span class="flex items-center gap-[6px] truncate text-[13px] text-[#4d4d4d] dark:text-[#cdcdcd]">
                            <i
                              class="pi pi-clock text-[14px]"
                              aria-hidden="true"
                            />
                            {{ t('chat.startup.queued') }}
                          </span>
                          <button
                            type="button"
                            class="h-[30px] shrink-0 cursor-pointer rounded-full px-[8px] text-[13px] font-medium underline"
                            @click="emit('cancel')"
                          >
                            {{ t('chat.startup.cancel') }}
                          </button>
                        </template>
                      </div>
                      <div class="flex shrink-0 items-center gap-[6px]">
                        <span
                          :class="['mr-[4px] h-[12px] w-[112px] rounded-[4px]', SKELETON]"
                          aria-hidden="true"
                        />
                        <span
                          class="flex size-[30px] items-center justify-center text-[#b4b4b4] dark:text-[#676767]"
                          aria-hidden="true"
                        >
                          <i class="pi pi-microphone text-[14px]" />
                        </span>
                        <button
                          type="button"
                          class="flex size-[30px] cursor-pointer items-center justify-center rounded-full disabled:cursor-default"
                          :class="sendButtonClasses"
                          :aria-label="t('chat.startup.send_when_ready')"
                          :disabled="!queued && !draft.trim()"
                          @click="emit('queue')"
                        >
                          <i
                            class="pi text-[14px] font-bold"
                            :class="queued ? 'pi-clock' : 'pi-arrow-up'"
                            aria-hidden="true"
                          />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <!-- As tall as Open WebUI's suggestions, which take this place, so the box sits where Open WebUI's will. -->
            <div class="mx-auto mt-[8px] min-h-[172px] max-w-[672px] px-[20px]">
              <template v-if="showText && !failed">
                <ol
                  class="m-0 flex list-none flex-wrap justify-center gap-x-[28px] gap-y-[8px] p-0"
                  :aria-label="t('chat.startup.progress_label')"
                >
                  <li
                    v-for="(label, index) in stepLabels"
                    :key="label"
                    class="flex items-center gap-[8px] text-[13px] leading-[20px]"
                    :aria-current="index === stepIndex ? 'step' : undefined"
                  >
                    <i
                      class="pi text-[14px]"
                      :class="stepIconClasses(index)"
                      aria-hidden="true"
                    />
                    <span :class="index === stepIndex ? 'font-medium' : 'text-[#676767] dark:text-[#9b9b9b]'">{{ label }}</span>
                  </li>
                </ol>
                <p
                  v-if="slow"
                  role="status"
                  class="m-0 mt-[12px] flex items-center justify-center gap-[8px] text-[13px] leading-[20px] text-[#4d4d4d] dark:text-[#cdcdcd]"
                >
                  <i
                    class="pi pi-info-circle text-[14px]"
                    aria-hidden="true"
                  />
                  {{ t('chat.startup.slow') }}
                </p>
                <p
                  v-else-if="!queued"
                  class="m-0 mt-[12px] text-[13px] leading-[20px] text-[#9b9b9b] dark:text-[#676767]"
                >
                  {{ t('chat.startup.tip') }}
                </p>
              </template>

              <div
                v-if="failed"
                role="alert"
                class="flex flex-col items-center gap-[6px]"
              >
                <div class="flex items-center gap-[8px] text-[15px] font-semibold leading-[22px]">
                  <i
                    class="pi pi-exclamation-circle text-red-700 dark:text-red-400"
                    aria-hidden="true"
                  />
                  {{ t('chat.startup.failed_title') }}
                </div>
                <p class="m-0 text-[13px] leading-[20px] text-[#676767] dark:text-[#9b9b9b]">
                  {{ t('chat.startup.failed_description') }}
                </p>
                <div class="mt-[10px] flex gap-[8px]">
                  <Button
                    :label="t('chat.startup.retry')"
                    icon="pi pi-refresh"
                    rounded
                    @click="emit('retry')"
                  />
                  <Button
                    v-if="canOpenAnyway"
                    :label="t('chat.startup.open_anyway')"
                    severity="secondary"
                    variant="outlined"
                    rounded
                    @click="emit('openAnyway')"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { CHAT_DRAFT_MAX_LENGTH, CHAT_STARTUP_STEPS } from '@core/composables/chat/useChatStartup'

import type { ChatAssistant, ChatStartupStep } from '@core/composables/chat/useChatStartup'

const SKELETON = 'bg-black/[0.07] dark:bg-white/[0.08]'
const RAIL_ICONS = 4
const NAVBAR_ICONS = 2

const props = defineProps<{
  step: ChatStartupStep
  showText: boolean
  slow: boolean
  failed: boolean
  canOpenAnyway: boolean
  firstLogin: boolean
  firstName: string | null
  /** The assistant the user's last chat opened with, which the chat will most likely show again. */
  assistant: ChatAssistant | null
  queued: boolean
}>()

const emit = defineEmits<{
  queue: []
  cancel: []
  retry: []
  openAnyway: []
}>()

const draft = defineModel<string>('draft', { required: true })

const { t } = useI18n()
const draftInput = ref<HTMLTextAreaElement | null>(null)

const stepIndex = computed(() => CHAT_STARTUP_STEPS.indexOf(props.step))
const stepLabels = computed(() => [t('chat.startup.step_session'), t('chat.startup.step_chat'), t('chat.startup.step_assistants')])

const greeting = computed(() => {
  if (props.firstLogin) {
    return props.firstName ? t('chat.startup.welcome_named', { name: props.firstName }) : t('chat.startup.welcome')
  }
  return props.firstName ? t('chat.startup.greeting_named', { name: props.firstName }) : t('chat.startup.greeting')
})

// Open WebUI names the assistant where the greeting is; showing it here leaves nothing to change at the hand-over.
const shownAssistant = computed(() => props.firstLogin ? null : props.assistant)
const subtitle = computed(() => {
  if (props.firstLogin) return props.showText ? t('chat.startup.first_login_note') : null
  return shownAssistant.value?.description ?? null
})

const sendButtonClasses = computed(() => {
  if (props.queued) return 'bg-[#676767] text-white'
  return draft.value.trim()
    ? 'bg-black text-white dark:bg-white dark:text-black'
    : 'bg-[#ececec] text-[#b4b4b4] dark:bg-[#333333] dark:text-[#676767]'
})

const stepIconClasses = (index: number) => {
  if (index < stepIndex.value) return 'pi-check-circle'
  if (index === stepIndex.value) return 'pi-spinner pi-spin'
  return 'pi-circle text-[#b4b4b4] dark:text-[#676767]'
}

// Enter while an input method composes a word confirms the word, not the message.
const onEnter = (event: KeyboardEvent) => {
  if (event.isComposing) return
  event.preventDefault()
  emit('queue')
}

onMounted(() => draftInput.value?.focus())
</script>
