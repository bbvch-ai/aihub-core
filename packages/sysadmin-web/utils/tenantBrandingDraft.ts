import { schemaMaxLength } from '@core/utils/schemaMaxLength'
import { schemaPattern } from '@core/utils/schemaPattern'

import type { BrandingDto, UpdateTenantBrandingRequest } from '~/sdk/client'

import { UpdateTenantBrandingRequestSchema } from '~/sdk/client/schemas.gen'

export type BrandingTextField = keyof UpdateTenantBrandingRequest

/** `keep` leaves the saved image, `remove` brings back the platform default, a file replaces it. */
export type BrandingImageChange = 'keep' | 'remove' | File

/**
 * What the branding form edits, sent only on Save. Text stays as typed and an empty field means the platform default;
 * the images are held as files until then, so the preview can show them before anything is stored.
 */
export type TenantBrandingDraft = Record<BrandingTextField, string> & {
  logo: BrandingImageChange
  favicon: BrandingImageChange
}

export const BRANDING_TITLE_MAX_LENGTH = schemaMaxLength(UpdateTenantBrandingRequestSchema, 'app_title')

const FIELD_PATTERNS: Partial<Record<BrandingTextField, RegExp | undefined>> = {
  primary_color: schemaPattern(UpdateTenantBrandingRequestSchema, 'primary_color'),
  accent_color: schemaPattern(UpdateTenantBrandingRequestSchema, 'accent_color'),
  font_family: schemaPattern(UpdateTenantBrandingRequestSchema, 'font_family'),
}

export function brandingDraftFrom(branding: BrandingDto): TenantBrandingDraft {
  return {
    app_title: branding.app_title ?? '',
    primary_color: branding.primary_color ?? '',
    accent_color: branding.accent_color ?? '',
    font_family: branding.font_family ?? '',
    logo: 'keep',
    favicon: 'keep',
  }
}

/** Every field back to the platform default, including the images the tenant has saved. */
export function platformDefaultDraft(saved: BrandingDto): TenantBrandingDraft {
  return {
    app_title: '',
    primary_color: '',
    accent_color: '',
    font_family: '',
    logo: saved.logo_image_id ? 'remove' : 'keep',
    favicon: saved.favicon_image_id ? 'remove' : 'keep',
  }
}

/** The values as the API stores them (trimmed, colours in lower case), so they compare exactly with a saved branding. */
export function brandingValuesFrom(draft: TenantBrandingDraft): Required<UpdateTenantBrandingRequest> {
  const valueOf = (text: string) => text.trim() || null
  return {
    app_title: valueOf(draft.app_title),
    primary_color: valueOf(draft.primary_color)?.toLowerCase() ?? null,
    accent_color: valueOf(draft.accent_color)?.toLowerCase() ?? null,
    font_family: valueOf(draft.font_family),
  }
}

/** The CSS font list a branded font produces: the font first, then the platform's own, as `useApplyBranding` sets it. */
export function brandingFontStack(fontFamily: string): string {
  return `"${fontFamily}", var(--aihub-platform-font-family)`
}

export function brandingFieldIsValid(field: BrandingTextField, text: string): boolean {
  const value = text.trim()
  return !value || (FIELD_PATTERNS[field]?.test(value) ?? true)
}

export function brandingDraftIsValid(draft: TenantBrandingDraft): boolean {
  return (Object.keys(FIELD_PATTERNS) as BrandingTextField[]).every(field => brandingFieldIsValid(field, draft[field]))
}

/** Whether the draft already shows the platform default everywhere, images included. */
export function brandingDraftIsPlatformDefault(draft: TenantBrandingDraft, saved: BrandingDto): boolean {
  const imageIsDefault = (change: BrandingImageChange, savedImageId: string | null | undefined) =>
    change === 'remove' || (change === 'keep' && !savedImageId)
  return Object.values(brandingValuesFrom(draft)).every(value => value === null)
    && imageIsDefault(draft.logo, saved.logo_image_id)
    && imageIsDefault(draft.favicon, saved.favicon_image_id)
}

export function brandingDraftDiffers(draft: TenantBrandingDraft, saved: BrandingDto): boolean {
  const values = brandingValuesFrom(draft)
  return draft.logo !== 'keep'
    || draft.favicon !== 'keep'
    || (Object.keys(values) as BrandingTextField[]).some(field => values[field] !== (saved[field] ?? null))
}
