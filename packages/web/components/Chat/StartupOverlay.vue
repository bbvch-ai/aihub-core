<template>
  <!--
    Laid out like Open WebUI's empty chat (collapsed sidebar, centred column, 752px input box), with its colours rather
    than the brand's, so the switch to the real chat fills the placeholders but moves nothing.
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
                  :src="openWebuiLogo"
                  class="mb-[2px] size-[40px] shrink-0 rounded-[16px]"
                  alt=""
                  aria-hidden="true"
                  draggable="false"
                >
                <h1 class="m-0 flex items-center text-[24px] font-normal leading-[32px]">
                  <span
                    v-if="welcome"
                    class="line-clamp-1"
                  >{{ welcome }}</span>
                  <span
                    v-else
                    :class="['h-[24px] w-[224px] rounded-[8px]', SKELETON]"
                    aria-hidden="true"
                  />
                </h1>
              </div>

              <div class="mb-[8px] mt-[4px] flex">
                <p
                  v-if="welcome"
                  class="m-0 mt-[2px] line-clamp-2 max-w-[576px] px-[8px] text-[14px] leading-[20px] text-[#9b9b9b] dark:text-[#b4b4b4]"
                >
                  {{ t('chat.startup.first_login_note') }}
                </p>
              </div>

              <div class="w-full max-w-screen-md py-[12px]">
                <div class="px-[8px]">
                  <div
                    class="flex flex-col rounded-[24px] border border-[#ececec]/50 bg-white shadow-lg dark:border-[#262626]/50 dark:bg-[#9b9b9b]/5 dark:shadow-none"
                    aria-hidden="true"
                  >
                    <span class="mx-[14px] mt-[12px] flex h-[26px] items-center">
                      <span :class="['h-[12px] w-[200px] rounded-[4px]', SKELETON]" />
                    </span>
                    <div class="my-[8px] flex h-[30px] items-center justify-between px-[8px]">
                      <span class="flex size-[30px] items-center justify-center">
                        <span :class="['size-[16px] rounded-[4px]', SKELETON]" />
                      </span>
                      <div class="flex items-center gap-[6px]">
                        <span :class="['mr-[4px] h-[12px] w-[112px] rounded-[4px]', SKELETON]" />
                        <span class="flex size-[30px] items-center justify-center">
                          <span :class="['size-[16px] rounded-[4px]', SKELETON]" />
                        </span>
                        <span :class="['size-[30px] rounded-full', SKELETON]" />
                      </div>
                    </div>
                  </div>
                </div>
                <!-- Where Open WebUI writes its disclaimer, and as tall. -->
                <div class="mt-[14px] h-[16px]">
                  <!-- All steps side by side do not fit a phone, which shows the first unfinished one only. -->
                  <ol
                    v-if="showText && !failed"
                    class="m-0 flex list-none justify-center gap-x-[20px] p-0"
                    :aria-label="t('chat.startup.progress_label')"
                  >
                    <li
                      v-for="{ step, state, label } in stepItems"
                      :key="step"
                      class="items-center gap-[6px] whitespace-nowrap text-[12px] leading-[16px]"
                      :class="step === phoneStep ? 'flex' : 'hidden [@container(min-width:672px)]:flex'"
                      :aria-current="state === 'running' ? 'step' : undefined"
                    >
                      <i
                        class="pi text-[12px]"
                        :class="STEP_ICONS[state]"
                        aria-hidden="true"
                      />
                      <span :class="state === 'running' ? 'font-medium' : 'text-[#676767] dark:text-[#9b9b9b]'">{{ label }}</span>
                    </li>
                  </ol>
                </div>
              </div>
            </div>

            <!-- Open WebUI's suggestions: a header and a 144px list. A slow start is explained where the header goes. -->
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
                  <div class="mb-[4px] flex h-[16px] items-center gap-[4px] text-[12px] leading-[16px] text-[#676767] dark:text-[#b4b4b4]">
                    <template v-if="!slow">
                      <span
                        :class="['size-[12px] rounded-[3px]', SKELETON]"
                        aria-hidden="true"
                      />
                      <span
                        :class="['h-[10px] w-[61px] rounded-[4px]', SKELETON]"
                        aria-hidden="true"
                      />
                    </template>
                    <output :class="{ 'w-full text-center': slow }">{{ slow ? t('chat.startup.slow') : '' }}</output>
                  </div>
                  <div
                    class="h-[144px]"
                    aria-hidden="true"
                  >
                    <div
                      v-for="(widths, index) in SUGGESTION_WIDTHS"
                      :key="index"
                      class="flex h-[48px] flex-col gap-[10px] px-[10px] pt-[10px]"
                    >
                      <span :class="['h-[12px] rounded-[4px]', widths[0], SKELETON]" />
                      <span :class="['h-[10px] rounded-[4px]', widths[1], SKELETON]" />
                    </div>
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
// Open WebUI's empty chat shows its logo for an assistant without an icon. Bundled, and small enough to be inlined, because
// the overlay is up while Open WebUI is slow to answer and the page's CSP allows no images from it.
import openWebuiLogo from '@core/assets/images/open-webui-logo.png'
import { CHAT_STARTUP_STEPS } from '@core/composables/chat/useChatStartup'

import type { ChatStartupStep, ChatStartupStepState } from '@core/composables/chat/useChatStartup'

const SKELETON = 'bg-black/[0.07] dark:bg-white/[0.08]'
const RAIL_ICONS = 4
const NAVBAR_ICONS = 2
// Three of Open WebUI's suggestions fill its 144px list: a title and a line under it each.
const SUGGESTION_WIDTHS = [['w-[132px]', 'w-[176px]'], ['w-[104px]', 'w-[212px]'], ['w-[164px]', 'w-[148px]']]

const STEP_ICONS: Record<ChatStartupStepState, string> = {
  done: 'pi-check-circle',
  running: 'pi-spinner pi-spin',
  waiting: 'pi-circle text-[#b4b4b4] dark:text-[#676767]',
}

const props = defineProps<{
  steps: Record<ChatStartupStep, ChatStartupStepState>
  showText: boolean
  slow: boolean
  failed: boolean
  canOpenAnyway: boolean
  firstLogin: boolean
  firstName: string | null
}>()

const emit = defineEmits<{
  retry: []
  openAnyway: []
}>()

const { t } = useI18n()

const stepLabels = computed<Record<ChatStartupStep, string>>(() => ({
  chat: t('chat.startup.step_chat'),
  assistants: t('chat.startup.step_assistants'),
}))
const stepItems = computed(() => CHAT_STARTUP_STEPS.map((step: ChatStartupStep) => ({
  step,
  state: props.steps[step],
  label: stepLabels.value[step],
})))
const phoneStep = computed(() => CHAT_STARTUP_STEPS.find((step: ChatStartupStep) => props.steps[step] !== 'done') ?? 'assistants')

// Only a first login has a heading of its own; otherwise the chat's assistant goes there, which is not known yet.
const welcome = computed(() => {
  if (!props.firstLogin || !props.showText) return null
  return props.firstName ? t('chat.startup.welcome_named', { name: props.firstName }) : t('chat.startup.welcome')
})
</script>
