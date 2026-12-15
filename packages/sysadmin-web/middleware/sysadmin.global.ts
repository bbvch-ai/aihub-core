import { getMyIdentity } from '~/sdk/client'

// Return redirect locations so a delayed identity check cannot redirect a newer navigation.
// See web's middleware/home-redirect.ts.

const AUTH_PATH = /^\/(en|de|fr|it)\/auth(\/|$)/
const SYSADMIN_REQUIRED_PATH = /^\/(en|de|fr|it)\/sysadmin-required(\/|$)/
const SYSADMIN_SECTION = /^\/(en|de|fr|it)\/(tenants|access-matrix|openwebui)(\/|$)/

export default defineNuxtRouteMiddleware(async (to) => {
  // Let OIDC callbacks complete and avoid a redirect loop on the insufficient-rights page.
  if (AUTH_PATH.test(to.path) || SYSADMIN_REQUIRED_PATH.test(to.path)) return

  const { $i18n } = useNuxtApp()
  const locale = $i18n.locale.value

  let identity: { is_sys_admin?: boolean } | null = null
  try {
    // This endpoint does not use tenant_id, so it works before tenant selection.
    identity = await getMyIdentity({
      composable: '$fetch',
      path: { tenant_id: 'active' },
    })
  }
  catch (error) {
    console.error('sysadmin middleware: failed to verify sysadmin status', error)
    return `/${locale}/auth/login`
  }

  if (!identity?.is_sys_admin) {
    return `/${locale}/sysadmin-required`
  }

  if (!SYSADMIN_SECTION.test(to.path)) {
    // The Nuxt layer also inherits the main app's pages; keep this app in its management sections.
    return { path: `/${locale}/tenants`, replace: true }
  }
})
