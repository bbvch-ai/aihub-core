import { getAgentInstance } from '@core/sdk/client'

// A deleted agent's address stays reachable from the history, a bookmark or another tab, and the agent's pages have no
// state for an agent that is not there. Only a missing agent (404) or one the user may not see (403) ends on the error
// page: this is no access control, the API decides that, so any other failure is left to the page's own query.
// Checked on every navigation of the subtree: on a page load `from` already is the target route, so comparing the
// two would skip the very navigation that needs the check.
export default defineNuxtRouteMiddleware(async (to) => {
  const tenantId = to.params.tenant as string | undefined
  const agentClass = to.params.agent_class as string | undefined
  const agentId = to.params.agent_id as string | undefined
  if (!tenantId || !agentClass || !agentId) return

  const { $i18n } = useNuxtApp()
  try {
    await getAgentInstance({
      composable: '$fetch',
      path: { tenant_id: tenantId, agent_class: agentClass, agent_id: agentId },
    })
  }
  catch (error) {
    const statusCode = httpStatusOf(error)
    if (statusCode === 403 || statusCode === 404) return abortNavigation(httpErrorFor(statusCode, $i18n))
  }
})
