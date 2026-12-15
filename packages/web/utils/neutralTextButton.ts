/**
 * Keeps a text button neutral under a tenant's branding. Text buttons take the primary colour for their icon, hover and
 * press, so without these the navigation rail and the top bar would wear the brand colour, not just the active app.
 */
export const NEUTRAL_TEXT_BUTTON_CLASSES = [
  '!text-surface-950 hover:!bg-surface-50 active:!bg-surface-100',
  'dark:!text-surface-50 dark:hover:!bg-surface-50/[.04] dark:active:!bg-surface-50/[.16]',
].join(' ')
