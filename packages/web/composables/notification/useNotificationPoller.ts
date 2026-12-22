import { getNotifications, type NotificationDto } from '@core/sdk/client'
import { useIntervalFn } from '@vueuse/core'
import { useToast } from 'primevue/usetoast'

// What every notification route is guarded on: the service rule also meets their own `aihub.user.?>`.
export const NOTIFICATION_SERVICE_PERMISSION = 'aihub.user.service.notification'

export const useNotificationPoller = (options?: {
  pollingInterval?: number
  enabled?: boolean
}) => {
  const { tenantId } = useTenant()
  const toast = useToast()
  const queryCache = useQueryCache()
  const tenantReady = useTenantReady()
  const { canAccess: canReadNotifications, recheckAccess } = useCanAccess(NOTIFICATION_SERVICE_PERMISSION)
  const pollingAllowed = computed(() => tenantReady.value && canReadNotifications.value)

  const knownUnreadIds = ref(new Set<string>())

  const { data: unreadResponse, error: pollError, refetch } = useQuery({
    key: () => ['tenant', tenantId.value, 'notifications_poller_data'],
    query: () =>
      getNotifications({
        composable: '$fetch',
        path: { tenant_id: tenantId.value! },
        query: { read: false, page_size: 100 },
      }),
    enabled: pollingAllowed,
  })

  watch(pollError, (error) => {
    if (error && httpStatusOf(error) === 403) {
      recheckAccess()
    }
  })

  watch(unreadResponse, (newData) => {
    const newNotifications = newData?.notifications
    if (!newNotifications) return

    let hasNew = false
    newNotifications.forEach((notification: NotificationDto) => {
      if (!knownUnreadIds.value.has(notification.id)) {
        hasNew = true
        toast.add({
          severity: notification.type,
          summary: notification.title,
          detail: notification.message,
          life: 5000,
        })
      }
    })

    knownUnreadIds.value = new Set(newNotifications.map(n => n.id))

    if (hasNew) {
      queryCache.invalidateQueries({ key: ['tenant', tenantId.value, 'notifications'] })
    }
  })

  const pollingInterval = options?.pollingInterval ?? 30_000
  const enabled = options?.enabled ?? true

  // refetch() fetches even while the query is disabled, so the interval has to ask for itself.
  useIntervalFn(() => {
    if (pollingAllowed.value) {
      refetch()
    }
  }, pollingInterval, { immediate: enabled })
}
