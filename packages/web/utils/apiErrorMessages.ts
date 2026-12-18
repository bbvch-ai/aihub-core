// What the API says went wrong, as lines a person can read. FastAPI answers with a plain string, a
// list of pydantic errors, or an object carrying a `message`; a save the configuration access check
// refuses (403) adds one `violation` per resource the user may not reference, each with its own
// message. Those per-resource lines are the useful part, so they replace the generic message.

type ValidationItem = { msg: string }
type ConfigViolation = { message: string }

const isValidationList = (detail: unknown): detail is ValidationItem[] =>
  Array.isArray(detail) && detail.every(item => typeof item?.msg === 'string')

const violationsOf = (detail: unknown): ConfigViolation[] => {
  const violations = (detail as { violations?: unknown } | null)?.violations
  return Array.isArray(violations)
    ? violations.filter((violation): violation is ConfigViolation => typeof violation?.message === 'string')
    : []
}

export const apiErrorMessages = (detail: unknown): string[] => {
  if (typeof detail === 'string') return [detail]
  if (isValidationList(detail)) return detail.map(item => item.msg)
  const violations = violationsOf(detail)
  if (violations.length) return [...new Set(violations.map(violation => violation.message))]
  const message = (detail as { message?: unknown } | null)?.message
  return typeof message === 'string' ? [message] : []
}

// The API answers this when the acting tenant is no longer the user's; the user must pick another one.
export const isTenantAccessLost = (status: number | undefined, detail: unknown): boolean =>
  status === 403 && detail === 'Access denied'

export const isConfigAccessRefusal = (detail: unknown): boolean => violationsOf(detail).length > 0

// ofetch rejects with a FetchError carrying the parsed body as `data` and the HTTP status.
export const apiErrorDetailOf = (error: unknown): unknown =>
  (error as { data?: { detail?: unknown } } | null)?.data?.detail

export const apiErrorStatusOf = (error: unknown): number | undefined =>
  (error as { statusCode?: number } | null)?.statusCode

// Spread into an SDK call whose caller shows the error itself. The generated client merges
// `onRequest`/`onResponse` with the global config but replaces `onResponseError`, so this keeps the
// global toast in app.vue from adding a second one for the same failure; useApiErrorToast then also
// takes over the global handler's redirect when the tenant is no longer accessible.
export const CALLER_SHOWS_ERRORS = {
  onResponseError: (): void => {},
} as const
