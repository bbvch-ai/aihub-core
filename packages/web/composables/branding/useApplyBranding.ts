import { AIHubPreset } from '@core/themes/aihub-theme'
import { usePreset } from '@primeuix/themes'

import type { BrandingDto } from '@core/sdk/client'
import type { MaybeRefOrGetter } from 'vue'

const FONT_VARIABLE = '--aihub-font-family'

// The theme and the font variable are global, so whether a branding coloured them, and which call applied last, is
// global too.
let themeIsBranded = false
let latestApplication = 0

/**
 * Puts a branding on the whole page: theme colours, font, tab title and favicon. The platform look comes back when
 * the calling component goes away, otherwise leaving a branded tenant's layout for the login page would keep its
 * colours, but only if no later call has applied its own: a screen that replaces another (the error page replaces
 * the whole app) sets up before the one it replaces goes away. An unbranded branding never touches the theme.
 */
export function useApplyBranding(branding: MaybeRefOrGetter<BrandingDto | undefined>) {
  const resolved = useResolvedBranding(branding)
  const lastApplied = useLastAppliedBranding()
  const application = ++latestApplication

  watch(() => toValue(branding), (value) => {
    lastApplied.value = value
  }, { immediate: true })

  watch(
    () => [toValue(branding)?.primary_color, toValue(branding)?.accent_color] as const,
    ([primaryColor, accentColor]) => {
      const hasColors = Boolean(primaryColor || accentColor)
      if (!hasColors && !themeIsBranded) return
      usePreset(AIHubPreset, brandingPresetOverrides({ primary_color: primaryColor, accent_color: accentColor }))
      themeIsBranded = hasColors
    },
    { immediate: true },
  )

  watch(
    () => toValue(branding)?.font_family,
    (fontFamily) => {
      const root = document.documentElement.style
      if (fontFamily) root.setProperty(FONT_VARIABLE, `"${fontFamily}", var(--aihub-platform-font-family)`)
      else root.removeProperty(FONT_VARIABLE)
    },
    { immediate: true },
  )

  useHead({
    title: resolved.appTitle,
    link: [{ key: 'favicon', rel: 'icon', href: resolved.faviconUrl }],
  })

  onScopeDispose(() => {
    if (application !== latestApplication) return
    if (themeIsBranded) usePreset(AIHubPreset)
    themeIsBranded = false
    document.documentElement.style.removeProperty(FONT_VARIABLE)
  })

  return resolved
}
