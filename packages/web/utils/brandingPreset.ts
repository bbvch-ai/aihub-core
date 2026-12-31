import { palette } from '@primeuix/themes'

import type { BrandingDto } from '@core/sdk/client'

type Shades = Record<50 | 100 | 200 | 300 | 400 | 500 | 600 | 700 | 800 | 900 | 950, string>

const LIGHT_TEXT = '#ffffff'
const DARK_TEXT = '#0d0d0d'

function channelLuminance(channel: number): number {
  const value = channel / 255
  return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
}

function relativeLuminance(hex: string): number {
  const [red, green, blue] = [1, 3, 5].map(start => channelLuminance(Number.parseInt(hex.slice(start, start + 2), 16)))
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue
}

/** White or near-black, whichever contrasts more (WCAG), so a light brand colour keeps its button labels readable. */
export function readableTextColor(hex: string): string {
  const luminance = relativeLuminance(hex)
  return 1.05 / (luminance + 0.05) >= (luminance + 0.05) / 0.05 ? LIGHT_TEXT : DARK_TEXT
}

function stateColors(shades: Shades, base: 400 | 500, hover: 300 | 600, active: 200 | 700) {
  return {
    color: shades[base],
    contrastColor: readableTextColor(shades[base]),
    hoverColor: shades[hover],
    activeColor: shades[active],
  }
}

function highlightColors(shades: Shades, base: 400 | 500, focus: 300 | 600) {
  return {
    background: shades[base],
    focusBackground: shades[focus],
    color: readableTextColor(shades[base]),
    focusColor: readableTextColor(shades[focus]),
  }
}

/**
 * What a tenant's colours put over the platform preset. Pure, so a preview can apply a draft that was never
 * saved. The primary palette also replaces the greys behind Tailwind's `primary-*` classes, which
 * `tailwindcss-primeui` reads from the same variables.
 */
export function brandingPresetOverrides(branding: Pick<BrandingDto, 'primary_color' | 'accent_color'>) {
  const light: Record<string, object> = {}
  const dark: Record<string, object> = {}
  const semantic: Record<string, object> = { colorScheme: { light, dark } }

  if (branding.primary_color) {
    const shades = palette(branding.primary_color) as Shades
    semantic.primary = shades
    light.primary = stateColors(shades, 500, 600, 700)
    dark.primary = stateColors(shades, 400, 300, 200)
  }
  if (branding.accent_color) {
    const shades = palette(branding.accent_color) as Shades
    light.highlight = highlightColors(shades, 500, 600)
    dark.highlight = highlightColors(shades, 400, 300)
  }
  return { semantic }
}
