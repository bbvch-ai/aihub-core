import { getAgentInstance } from '@core/sdk/client'

// A deleted agent's address stays reachable from the history, a bookmark or another tab, and its pages have no state
// for an agent that is not there: the overview used to stop mid-render with its loading bar running forever. So the
// agent is looked up before any of its pages opens, and a refusal ends on the error page with the API's status.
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
    return abortNavigation(httpErrorFor(httpStatusOf(error), $i18n))
  }
})
