// What the API says went wrong, in the shape the error toast lays out: a reason, the resources concerned, and what
// the user can do. FastAPI answers with a plain string, a list of pydantic errors, or an object. A refusal (403)
// carries `{ message, items, hint? }`; a save the configuration access check refuses also keeps one `violation`
// per resource the user may not reference, and the toast then adds the generic hint when the API gave none.

export type ErrorToastDetail = {
  reason?: string
  items?: string[]
  hint?: string
}

type Translator = {
  t: (key: string) => string
  te: (key: string) => boolean
}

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

const stringsOf = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

const optionalStringOf = (value: unknown): string | undefined =>
  typeof value === 'string' && value ? value : undefined

const statusTextOf = (status: number | undefined, { t, te }: Translator): string => {
  const statusKey = `http_error.code.${status}`
  return status && te(statusKey) ? t(statusKey) : t('http_error.unknown')
}

const objectDetailOf = (detail: object, status: number | undefined, translator: Translator): ErrorToastDetail => {
  const { message, items, hint } = detail as { message?: unknown, items?: unknown, hint?: unknown }
  const violations = violationsOf(detail)
  const listedItems = stringsOf(items)
  return {
    reason: optionalStringOf(message) ?? statusTextOf(status, translator),
    items: listedItems.length ? listedItems : [...new Set(violations.map(violation => violation.message))],
    hint: optionalStringOf(hint) ?? (violations.length ? translator.t('http_error.access_refused_hint') : undefined),
  }
}

export const apiErrorToastDetail = (
  detail: unknown,
  status: number | undefined,
  translator: Translator,
): ErrorToastDetail => {
  if (typeof detail === 'string' && detail) return { reason: detail }
  if (isValidationList(detail)) {
    return { reason: statusTextOf(status, translator), items: detail.map(item => item.msg) }
  }
  if (detail && typeof detail === 'object') return objectDetailOf(detail, status, translator)
  return { reason: statusTextOf(status, translator) }
}

export const isErrorToastDetail = (detail: unknown): detail is ErrorToastDetail =>
  !!detail
  && typeof detail === 'object'
  && !Array.isArray(detail)
  && ['reason', 'items', 'hint'].some(key => key in detail)

// The API answers this when the acting tenant is no longer the user's; the user must pick another one.
export const isTenantAccessLost = (status: number | undefined, detail: unknown): boolean =>
  status === 403 && detail === 'Access denied'

// ofetch rejects with a FetchError carrying the parsed body as `data` and the HTTP status.
export const apiErrorDetailOf = (error: unknown): unknown =>
  (error as { data?: { detail?: unknown } } | null)?.data?.detail

export const apiErrorStatusOf = (error: unknown): number | undefined =>
  (error as { statusCode?: number } | null)?.statusCode

export const apiErrorToastDetailOf = (error: unknown, translator: Translator): ErrorToastDetail =>
  apiErrorToastDetail(apiErrorDetailOf(error), apiErrorStatusOf(error), translator)

// Spread into an SDK call whose caller shows the error itself. The generated client merges
// `onRequest`/`onResponse` with the global config but replaces `onResponseError`, so this keeps the
// global toast in app.vue from adding a second one for the same failure; useApiErrorToast then also
// takes over the global handler's redirect when the tenant is no longer accessible.
export const CALLER_SHOWS_ERRORS = {
  onResponseError: (): void => {},
} as const
