import { getSuite } from '@core/sdk/client'

// Hiding an app from the navigation is not access control: its pages stay reachable by URL. Admission is decided by
// the same /suites answer the navigation is built from, so a page and the app list can never disagree about who is
// offered the app. A page opts in with definePageMeta({ middleware: 'suite-app', suiteAppPath: '/service/<app>' });
// Nuxt collects middleware and vue-router merges meta from every matched record, so this guards the page's subtree.
async function isOfferedApp(tenantId: string, appPath: string): Promise<boolean> {
  const suite = await getSuite({ composable: '$fetch', path: { tenant_id: tenantId } })
  return suite.services.some(service => service.path === appPath)
}

// An ofetch FetchError carries the HTTP status; anything else (a network failure, the HTML guard's 2xx) reports 500.
function httpStatusOf(error: unknown): number {
  const status = (error as { status?: unknown } | null)?.status
  return typeof status === 'number' && status >= 400 ? status : 500
}

export default defineNuxtRouteMiddleware(async (to) => {
  const tenantId = to.params.tenant as string | undefined
  if (!tenantId) return

  const { $i18n } = useNuxtApp()
  const refuse = (statusCode: number) => {
    const key = `http_error.code.${statusCode}`
    return abortNavigation(createError({
      statusCode,
      statusMessage: $i18n.t($i18n.te(key) ? key : 'http_error.code.500'),
      fatal: true,
    }))
  }

  const appPath = to.meta.suiteAppPath
  if (typeof appPath !== 'string') {
    console.error('suite-app middleware: the page names no suiteAppPath')
    return refuse(403)
  }
  try {
    if (!(await isOfferedApp(tenantId, appPath))) return refuse(403)
  }
  catch (error) {
    // Fail closed — an unreadable suite is not a licence to open the app — but report the status that refused it.
    console.error('suite-app middleware: failed to read the suite', error)
    return refuse(httpStatusOf(error))
  }
})
