import { AIHubPreset } from '@core/themes/aihub-theme'
import { usePreset } from '@primeuix/themes'

import type { BrandingDto } from '@core/sdk/client'
import type { MaybeRefOrGetter } from 'vue'

const FONT_VARIABLE = '--aihub-font-family'

/**
 * Puts a branding on the whole page: theme colours, font, tab title and favicon. The theme is global, so the
 * platform look comes back when the calling component goes away; otherwise leaving a branded tenant's layout
 * for the login page would keep its colours. An unbranded branding never touches the theme at all.
 */
export function useApplyBranding(branding: MaybeRefOrGetter<BrandingDto | undefined>) {
  const resolved = useResolvedBranding(branding)
  let themed = false

  watch(
    () => [toValue(branding)?.primary_color, toValue(branding)?.accent_color] as const,
    ([primaryColor, accentColor]) => {
      const hasColors = Boolean(primaryColor || accentColor)
      if (!hasColors && !themed) return
      usePreset(AIHubPreset, brandingPresetOverrides({ primary_color: primaryColor, accent_color: accentColor }))
      themed = hasColors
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
    if (themed) usePreset(AIHubPreset)
    document.documentElement.style.removeProperty(FONT_VARIABLE)
  })

  return resolved
}
