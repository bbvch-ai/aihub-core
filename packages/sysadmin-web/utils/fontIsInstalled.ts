const SAMPLE = 'mmmmmmmmmmlli WQ@0123456789'
const GENERIC_FAMILIES = ['monospace', 'serif', 'sans-serif']

/**
 * Whether this browser can draw a font by name. It measures a sample in the font with each generic family behind it: a
 * missing font leaves only the generic family, so every width then equals the generic family's own.
 */
export function fontIsInstalled(fontFamily: string): boolean {
  const context = document.createElement('canvas').getContext('2d')
  // Without a canvas the check cannot tell, so it does not warn.
  if (!context) return true
  const widthIn = (font: string) => {
    context.font = `72px ${font}`
    return context.measureText(SAMPLE).width
  }
  return GENERIC_FAMILIES.some(generic => widthIn(`"${fontFamily}", ${generic}`) !== widthIn(generic))
}
