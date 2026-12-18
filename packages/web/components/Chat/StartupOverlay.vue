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
                <img
                  v-if="shownAssistant?.icon"
                  :src="shownAssistant.icon"
                  class="mb-[2px] size-[40px] shrink-0 rounded-[16px]"
                  alt=""
                  aria-hidden="true"
                  draggable="false"
                >
                <span
                  v-else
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
                  class="m-0 mt-[2px] line-clamp-2 max-w-[576px] px-[8px] text-[14px] leading-[20px] text-[#9b9b9b] dark:text-[#b4b4b4]"
                >
                  {{ subtitle }}
                </p>
              </div>

              <div class="w-full max-w-screen-md py-[12px]">
                <div class="px-[8px]">
                  <div class="flex flex-col rounded-[24px] border border-[#ececec]/50 bg-white shadow-lg dark:border-[#262626]/50 dark:bg-[#9b9b9b]/5 dark:shadow-none">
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
                      class="mx-[14px] mt-[12px] block max-h-[210px] min-h-[26px] resize-none border-0 bg-transparent p-0 text-left text-[15px] leading-[26px] text-[#364153] outline-none [field-sizing:content] placeholder:text-[#676767] dark:text-[#d1d5dc] dark:placeholder:text-[#757575]"
                      @keydown.enter.exact="onEnter"
                    />
                    <div class="my-[8px] flex h-[30px] items-center justify-between gap-[12px] px-[8px]">
                      <div class="flex min-w-0 items-center gap-[8px]">
                        <span
                          class="flex size-[30px] shrink-0 items-center justify-center text-[#4e4e4e] dark:text-white"
                          aria-hidden="true"
                        >
                          <i class="pi pi-plus text-[16px]" />
                        </span>
                      </div>
                      <div class="flex shrink-0 items-center gap-[6px]">
                        <span
                          v-if="shownAssistant"
                          class="flex h-[28px] min-w-0 items-center gap-[10px] px-[8px] text-[13px] leading-[19.5px] text-[#676767] dark:text-[#cdcdcd]"
                          aria-hidden="true"
                        >
                          <span class="max-w-[174px] truncate">{{ shownAssistant.name }}</span>
                          <i class="pi pi-chevron-down shrink-0 !text-[9px]" />
                        </span>
                        <span
                          v-else
                          :class="['mr-[4px] h-[12px] w-[112px] rounded-[4px]', SKELETON]"
                          aria-hidden="true"
                        />
                        <span
                          class="flex size-[30px] items-center justify-center text-[#676767] dark:text-[#cdcdcd]"
                          aria-hidden="true"
                        >
                          <i class="pi pi-microphone text-[14px]" />
                        </span>
                        <button
                          type="button"
                          class="flex size-[30px] cursor-pointer items-center justify-center rounded-full disabled:cursor-default"
                          :class="sendButtonClasses"
                          :aria-label="queued ? t('chat.startup.cancel') : t('chat.startup.send_when_ready')"
                          :disabled="!queued && !draft.trim()"
                          @click="queued ? emit('cancel') : emit('queue')"
                        >
                          <i
                            class="pi text-[14px] font-bold"
                            :class="sendIcon"
                            aria-hidden="true"
                          />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
                <!-- Where Open WebUI writes its disclaimer, and as tall. -->
                <div class="mt-[14px] h-[16px]">
                  <ol
                    v-if="showText && !failed"
                    class="m-0 flex list-none justify-center gap-x-[20px] p-0"
                    :aria-label="t('chat.startup.progress_label')"
                  >
                    <li
                      v-for="(label, index) in stepLabels"
                      :key="label"
                      class="flex items-center gap-[6px] whitespace-nowrap text-[12px] leading-[16px]"
                      :aria-current="index === stepIndex ? 'step' : undefined"
                    >
                      <i
                        class="pi text-[12px]"
                        :class="stepIconClasses(index)"
                        aria-hidden="true"
                      />
                      <span :class="index === stepIndex ? 'font-medium' : 'text-[#676767] dark:text-[#9b9b9b]'">{{ label }}</span>
                    </li>
                  </ol>
                  <span
                    role="status"
                    class="sr-only"
                  >{{ slow ? t('chat.startup.slow') : '' }}</span>
                </div>
              </div>
            </div>

            <!-- Open WebUI's suggestions, or its footer line once the input holds text: a header and a 144px list. -->
            <div class="mx-auto mt-[8px] w-full max-w-[672px] text-left">
              <div class="mx-[20px]">
                <div
                  v-if="failed"
                  role="alert"
                  class="flex h-[164px] flex-col items-center justify-center gap-[6px] text-center"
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
                <template v-else>
                  <div
                    class="mb-[4px] flex h-[16px] items-center gap-[4px] text-[12px] leading-[16px] text-[#676767] dark:text-[#b4b4b4]"
                    aria-hidden="true"
                  >
                    <template v-if="hasDraft">
                      <span
                        v-if="footer"
                        class="w-full text-center"
                      >{{ footer }}</span>
                      <span
                        v-else
                        :class="['mx-auto h-[10px] w-[160px] rounded-[4px]', SKELETON]"
                      />
                    </template>
                    <template v-else>
                      <span :class="['size-[12px] rounded-[3px]', SKELETON]" />
                      <span :class="['h-[10px] w-[61px] rounded-[4px]', SKELETON]" />
                    </template>
                  </div>
                  <div
                    class="h-[144px]"
                    aria-hidden="true"
                  >
                    <template v-if="!hasDraft">
                      <div
                        v-for="(widths, index) in SUGGESTION_WIDTHS"
                        :key="index"
                        class="flex h-[48px] flex-col gap-[10px] px-[10px] pt-[10px]"
                      >
                        <span :class="['h-[12px] rounded-[4px]', widths[0], SKELETON]" />
                        <span :class="['h-[10px] rounded-[4px]', widths[1], SKELETON]" />
                      </div>
                    </template>
                  </div>
                </template>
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

import type { ChatShown, ChatStartupStep } from '@core/composables/chat/useChatStartup'

const SKELETON = 'bg-black/[0.07] dark:bg-white/[0.08]'
const RAIL_ICONS = 4
const NAVBAR_ICONS = 2
// Three of Open WebUI's suggestions fill its 144px list: a title and a line under it each.
const SUGGESTION_WIDTHS = [['w-[132px]', 'w-[176px]'], ['w-[104px]', 'w-[212px]'], ['w-[164px]', 'w-[148px]']]

const props = defineProps<{
  step: ChatStartupStep
  showText: boolean
  slow: boolean
  failed: boolean
  canOpenAnyway: boolean
  firstLogin: boolean
  firstName: string | null
  /** What the user's last new chat showed, which the chat will most likely show again. */
  shown: ChatShown | null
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
const shownAssistant = computed(() => props.firstLogin ? null : props.shown?.assistant ?? null)
const footer = computed(() => props.shown?.footer ?? null)
// Open WebUI swaps its suggestions for its footer line once the input holds text.
const hasDraft = computed(() => draft.value.trim() !== '')
const subtitle = computed(() => {
  if (props.firstLogin) return props.showText ? t('chat.startup.first_login_note') : null
  return shownAssistant.value?.description ?? null
})

// Black like Open WebUI's send and voice mode buttons, which take this place.
const sendButtonClasses = 'bg-black text-white dark:bg-white dark:text-black'
const sendIcon = computed(() => {
  if (props.queued) return 'pi-spinner pi-spin'
  return hasDraft.value ? 'pi-arrow-up' : 'pi-wave-pulse'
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
