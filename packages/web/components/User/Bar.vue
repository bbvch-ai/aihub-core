<template>
  <div class="flex flex-row items-center gap-5 pr-3">
    <TenantSwitcher />
    <CanAccess :permission="NOTIFICATION_SERVICE_PERMISSION">
      <NotificationsOverlay />
    </CanAccess>

    <Button
      v-tooltip.bottom="{ value: t('bar.toggle_dark_mode') }"
      :icon="isDark ? 'pi pi-sun' : 'pi pi-moon'"
      variant="text"
      rounded
      :class="NEUTRAL_TEXT_BUTTON_CLASSES"
      :aria-label="t('bar.toggle_dark_mode')"
      @click="toggleDarkMode()"
    />

    <div
      v-if="myUserIsLoading"
      class="flex flex-row gap-2"
    >
      <div class="flex flex-col gap-1">
        <Skeleton
          width="6rem"
          height="1rem"
        />
        <Skeleton
          width="10rem"
          height="1rem"
        />
      </div>
      <Skeleton
        shape="circle"
        size="2.5rem"
        class="mr-2"
      />
    </div>
    <div
      v-else
      class="flex items-center gap-5 pr-5"
    >
      <div>
        <p class="text-xs font-bold">
          {{ myUser?.name }}
        </p>
        <p class="text-xs">
          {{ myUser?.email }}
        </p>
      </div>
      <Avatar
        :image="myUser?.profile_image ?? undefined"
        :label="!myUser?.profile_image ? userInitials : undefined"
        shape="circle"
        size="normal"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import NotificationsOverlay from '@core/components/Notification/NotificationsOverlay.vue'
import { NOTIFICATION_SERVICE_PERMISSION } from '@core/composables/notification/useNotificationPoller'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { myUser, myUserIsLoading } = useMyUser()

const userInitials = computed(() =>
  myUser.value?.name?.split(' ').map(n => n[0]).join(''),
)

const isDark = useDarkMode()

function toggleDarkMode() {
  isDark.value = !isDark.value
}
</script>
