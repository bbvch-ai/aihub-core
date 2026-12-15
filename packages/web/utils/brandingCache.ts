import type { BrandingDto } from '@core/sdk/client'

const KEY_PREFIX = 'aihub-branding:'

/**
 * The branding last fetched for a key (`tenant:<id>`, or `instance`), so a reload or a tenant switch shows it at once
 * instead of flashing the platform look while the fresh copy loads. Session storage ends with the tab, so a shared
 * browser keeps no lasting record of which tenants someone saw.
 */
export function readCachedBranding(key: string): BrandingDto | undefined {
  try {
    const stored = sessionStorage.getItem(KEY_PREFIX + key)
    return stored ? (JSON.parse(stored) as BrandingDto) : undefined
  }
  catch {
    // Blocked or unreadable storage only costs the placeholder.
    return undefined
  }
}

export function cacheBranding(key: string, branding: BrandingDto): void {
  try {
    sessionStorage.setItem(KEY_PREFIX + key, JSON.stringify(branding))
  }
  catch {
    // A full or blocked storage only costs the placeholder.
  }
}
