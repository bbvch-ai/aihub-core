import { getSuite } from '@core/sdk/client'

// Hiding an app from the navigation is not access control: its pages stay reachable by URL. Admission is decided by
// the same /suites answer the navigation is built from, so a page and the app list can never disagree about who is
// offered the app. A page opts in with definePageMeta({ middleware: 'suite-app', suiteAppPath: '/service/<app>' });
// Nuxt collects middleware and vue-router merges meta from every matched record, so this guards the page's subtree.
async function isOfferedApp(tenantId: string, appPath: string): Promise<boolean> {
  const suite = await getSuite({ composable: '$fetch', path: { tenant_id: tenantId } })
  return suite.services.some(service => service.path === appPath)
}

export default defineNuxtRouteMiddleware(async (to) => {
  const tenantId = to.params.tenant as string | undefined
  if (!tenantId) return

  const { $i18n } = useNuxtApp()
  const refuse = (statusCode: number) => abortNavigation(httpErrorFor(statusCode, $i18n))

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
