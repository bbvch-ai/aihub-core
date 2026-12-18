<template>
  <div class="flex flex-row">
    <div class="relative h-[calc(100vh-50px)] w-full">
      <iframe
        ref="chatIframe"
        :key="iframeKey"
        :src="`${runtimeConfig.public.webui.url}/oauth/oidc/login`"
        width="100%"
        height="100%"
        title="Open WebUI"
        allow="clipboard-write 'src'; clipboard-read 'src'; microphone 'src'; camera 'src'; display-capture 'src'; fullscreen 'src'; geolocation 'src'; autoplay 'src'"
        @load="handleIframeLoad"
      />
      <!-- Long enough to cover Open WebUI fading in its own heading and suggestions underneath. -->
      <Transition
        leave-active-class="transition-opacity duration-300 ease-out"
        leave-to-class="opacity-0"
      >
        <ChatStartupOverlay
          v-if="startup.visible.value"
          v-model:draft="startup.draft.value"
          :step="startup.step.value"
          :show-text="startup.showText.value"
          :slow="startup.slow.value"
          :failed="startup.failed.value"
          :can-open-anyway="startup.sessionChecked.value"
          :first-login="firstLogin"
          :first-name="firstName"
          :shown="rememberedChat.shown.value"
          :queued="startup.queued.value"
          @queue="startup.queue"
          @cancel="startup.cancel"
          @retry="retryChat"
          @open-anyway="startup.dismiss"
        />
      </Transition>
    </div>
    <NuxtPage />

    <Dialog
      v-model:visible="mismatchDetected"
      :header="t('tenant.mismatch_warning')"
      modal
      :closable="false"
    >
      <p>{{ t('tenant.mismatch_description', { tenant: backendTenantName }) }}</p>
      <template #footer>
        <Button
          :label="t('tenant.mismatch_switch_action', { tenant: backendTenantName })"
          severity="secondary"
          @click="onSwitchToBackendTenant"
        />
        <Button
          v-if="urlTenant"
          :label="t('tenant.mismatch_use_this_tenant', { tenant: urlTenant.name })"
          icon="pi pi-refresh"
          @click="onUseUrlTenant"
        />
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { resolveThreadForDisplay } from '@core/sdk/client'
import { onBeforeUnmount, onMounted } from 'vue'

import type { ChatModelsMessage, ChatShown } from '@core/composables/chat/useChatStartup'
import type { TenantMembershipDto } from '@core/sdk/client'

// The OpenWebUI iframe signs in through Keycloak's SSO cookie, see middleware/auth.global.ts.
definePageMeta({
  embedsSsoIframe: true,
})

const { t } = useI18n()
const runtimeConfig = useRuntimeConfig()
const route = useRoute()
const router = useRouter()
const tenantPath = useTenantPath()
const localePath = useLocalePath()
const { mismatchDetected, backendTenantId, backendTenantName, refresh: refreshActiveTenant } = useTenantPolling()
const { setTenant, activateTenant, tenantId } = useTenant()
const { tenants } = useTenantMemberships()
// Undefined when the user is not a member of the URL's tenant: the backend refuses to make it active.
const urlTenant = computed(() => tenants.value?.find((tenant: TenantMembershipDto) => tenant.id === tenantId.value))
const { setOpenWebUIContext, updateOpenWebUIContext, clearOpenWebUIContext } = useOpenWebUIContext()
const chatIframe = ref<HTMLIFrameElement | null>(null)
const confirmedModTenant = computed(() =>
  backendTenantId.value === tenantId.value && !mismatchDetected.value ? tenantId.value ?? null : null,
)
const { sendModContext, clearModNotice } = useOpenWebuiMods(chatIframe, confirmedModTenant, runtimeConfig.public.webui.url)
const toast = useToast()
const firstLogin = ref(false)
const firstName = ref<string | null>(null)
const userSub = ref<string | null>(null)
const startup = useChatStartup(chatIframe, runtimeConfig.public.webui.url, firstLogin)
const rememberedChat = useRememberedNewChat(userSub, tenantId)

// Marks the first time the chat came up with assistants for this user in this browser; until then the user's
// Open WebUI account and access may still be in the making, which the overlay says.
const chatSeenKey = (sub: string) => `aihub_chat_seen:${sub}`

void useAuth().getUser().then((user) => {
  if (!user) return
  userSub.value = user.profile.sub
  firstName.value = user.profile.given_name ?? user.profile.name?.split(' ')[0] ?? null
  firstLogin.value = localStorage.getItem(chatSeenKey(user.profile.sub)) === null
})

watch(startup.models, (models: ChatModelsMessage | null) => {
  if (!models) return
  // The overlay had the focus; the chat input inside the frame takes it back once the frame does.
  chatIframe.value?.focus()
  if (models.count > 0 && userSub.value) localStorage.setItem(chatSeenKey(userSub.value), '1')
  if (models.count === 0 && firstLogin.value) {
    toast.add({ severity: 'info', summary: t('chat.startup.no_assistants'), life: 10_000 })
  }
  if (startup.queued.value && models.taken && !models.taken.sent) {
    toast.add({ severity: 'info', summary: t('chat.startup.queued_not_sent'), life: 8_000 })
  }
})

watch(startup.shown, (shown: ChatShown | null) => {
  if (shown) rememberedChat.remember(shown)
})

// Open WebUI's iframe goes to OpenWebUI first and to Keycloak next, so both connections are opened early.
const preconnectOrigins = [runtimeConfig.public.webui.url, runtimeConfig.public.oidc.authorityUrl]
  .filter(url => URL.canParse(url))
  .map(url => new URL(url).origin)
useHead({ link: [...new Set(preconnectOrigins)].map(href => ({ rel: 'preconnect', href })) })

async function onSwitchToBackendTenant() {
  if (!backendTenantId.value) return
  await setTenant(backendTenantId.value)
}

let initialLoadDone = false
const iframeKey = ref(0)

function reloadChat() {
  clearModNotice()
  initialLoadDone = false
  iframeKey.value++
}

// The typed draft is kept: it is handed to the new chat like the first time.
function retryChat() {
  reloadChat()
  startup.restart()
}

// The URL already names this tenant, so only the backend switches. OpenWebUI
// loaded the other tenant's models, so the iframe is recreated, and its first
// load must not count as a navigation away.
async function onUseUrlTenant() {
  if (!tenantId.value) return
  await activateTenant(tenantId.value)
  await refreshActiveTenant()
  reloadChat()
}

const handleIframeLoad = () => {
  sendModContext()
  startup.iframeLoaded()
  // Skip the initial load when iframe first renders OpenWebUI
  if (!initialLoadDone) {
    initialLoadDone = true
    return
  }

  // Subsequent loads mean the iframe navigated (e.g. Keycloak logout redirect).
  // Redirect to home without destroying the parent session — the local JWT
  // stays valid, so the rest of the app keeps working. When the user navigates
  // back here, the iframe re-triggers OIDC login against Keycloak.
  console.log('OpenWebUI iframe navigated away, redirecting to home')
  router.push(localePath('/'))
}

const VIEW_BY_ACTION: Record<string, string> = {
  'show-traces': 'tracing',
  'show-sources': 'sources',
  'show-memories': 'memories',
  'show-files': 'files',
}

const HANDLED_MESSAGE_TYPES = new Set([...Object.keys(VIEW_BY_ACTION), 'set-model-context', 'set-context'])

const openPanelView = (): string | null => {
  if (route.path.endsWith('/tracing')) return 'tracing'
  if (route.path.endsWith('/sources')) return 'sources'
  if (route.path.endsWith('/memories')) return 'memories'
  if (route.path.endsWith('/files')) return 'files'
  return null
}

// The action inside the iframe knows only the display, so the owning thread — the correct
// per-agent, salted one the pipe persisted events under — comes from the backend. Empty when no
// AI-Hub thread owns the display, which a plain-LLM message never does.
const resolveThreadId = async (displayId: string): Promise<string> => {
  try {
    const { thread_id } = await resolveThreadForDisplay({
      composable: '$fetch',
      path: { tenant_id: tenantId.value!, display_id: displayId },
    })
    return thread_id
  }
  catch (error) {
    console.warn('No AI-Hub thread found for display', displayId, error)
    return ''
  }
}

const handleMessage = async (event: MessageEvent) => {
  console.log('received post event', event)
  if (event.origin !== runtimeConfig.public.webui.url) return

  const data = event.data
  if (!HANDLED_MESSAGE_TYPES.has(data.type)) {
    console.log('Unknown message type:', data.type)
    return
  }

  const display_id = data.display_id as string
  if (!display_id) return

  // Explicit action-button click: open the requested side panel on the owning thread.
  const requestedView = VIEW_BY_ACTION[data.type]
  if (requestedView) {
    const thread_id = await resolveThreadId(display_id)
    // Leave the panel as-is rather than erroring when nothing owns the display.
    if (thread_id) {
      router.push(tenantPath(`/service/openai/${thread_id}/${display_id}/${requestedView}`))
    }
    return
  }

  // set-model-context: the inlet filter, which runs on every turn whatever routes it — including
  // a plain model, which reaches the API through OpenWebUI's own connection and no pipe at all.
  // It describes the turn from scratch, thread included, because a value it does not set is a
  // value the previous turn would otherwise lend to a report about this one.
  if (data.type === 'set-model-context') {
    setOpenWebUIContext({
      threadId: '',
      displayId: display_id,
      agentClass: (data.agent_class as string) ?? '',
      agentName: (data.agent_name as string) ?? '',
      model: (data.model as string) ?? '',
    })
    return
  }

  // set-context: the agent pipe, which alone knows the thread its events are persisted under.
  const thread_id = (data.thread_id as string) ?? ''
  updateOpenWebUIContext({ threadId: thread_id, displayId: display_id })

  // Keep an already-open panel synced. Only a resolved thread has a panel to sync to.
  if (!thread_id) return
  const view = openPanelView()
  if (view) {
    router.push(tenantPath(`/service/openai/${thread_id}/${display_id}/${view}`))
  }
}

onMounted(() => {
  window.addEventListener('message', handleMessage)
})

onBeforeUnmount(() => {
  window.removeEventListener('message', handleMessage)
  // The conversation is no longer on screen, so a report raised elsewhere must not claim it.
  clearOpenWebUIContext()
})
</script>
