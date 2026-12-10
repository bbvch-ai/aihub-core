interface NumberInputCeilingOptions {
  maximum: () => number | null | undefined
  locale: () => string | undefined
  minFractionDigits?: () => number | null | undefined
  maxFractionDigits: () => number | null | undefined
  useGrouping?: () => boolean | null | undefined
  setValue: (value: number) => void
}

/**
 * PrimeVue's InputNumber applies `max` only on blur, Enter and its spin buttons: a typed or pasted digit is inserted
 * unchecked, so a field shows values past its maximum and numbers JavaScript cannot hold exactly. Bound to the input's
 * wrapper in the capture phase, these handlers run before PrimeVue's own and turn an insertion whose result would pass
 * the bound into the bound itself, as PrimeVue does on blur: typing 20000 where 3600 is the most shows 3,600, so the
 * admin sees the limit rather than a digit that did nothing.
 *
 * Every field is also held to the values whose digits, fraction included, fit a double exactly: the FormKit wrapper
 * rounds to `maxFractionDigits` by multiplying by its power of ten, and from 2^53 on that product garbles the value
 * (999,999,999,999 became 999,999,999,999.0001 with six digits). The same bound keeps an integer within the 64-bit
 * integers the database stores.
 */
export const useNumberInputCeiling = (
  { maximum, locale, minFractionDigits, maxFractionDigits, useGrouping, setValue }: NumberInputCeilingOptions,
) => {
  const exactLimit = computed(() => Math.floor(Number.MAX_SAFE_INTEGER / 10 ** (maxFractionDigits() ?? 0)))
  const ceiling = computed(() => Math.min(maximum() ?? exactLimit.value, exactLimit.value))
  // PrimeVue formats with the locale's decimal sign, so it is the one character in the field that is not a digit,
  // a grouping mark or a sign and still matters.
  const decimalSign = computed(() => new Intl.NumberFormat(locale(), { minimumFractionDigits: 1 })
    .formatToParts(1)
    .find(part => part.type === 'decimal')?.value ?? '.')
  // The options PrimeVue formats with, so a bound written into the field reads as PrimeVue would show it.
  const numberFormat = computed(() => new Intl.NumberFormat(locale(), {
    useGrouping: useGrouping?.() ?? true,
    minimumFractionDigits: minFractionDigits?.() ?? undefined,
    maximumFractionDigits: maxFractionDigits() ?? undefined,
  }))

  const valueOf = (text: string): number | null => {
    const [integerPart = '', fractionPart = ''] = text.split(decimalSign.value)
    const integerDigits = integerPart.replace(/\D/g, '')
    const fractionDigits = fractionPart.replace(/\D/g, '')
    if (!integerDigits && !fractionDigits) return null
    const sign = /^\D*[-−]/.test(text) ? '-' : ''
    return Number(`${sign}${integerDigits || '0'}.${fractionDigits || '0'}`)
  }

  // More digits only move a value away from zero, so a positive value past the maximum can never come back within it.
  // A negative one can, which is why a negative maximum clamps only positive values while typing.
  const boundPassedBy = (value: number): number | null => {
    if (value > Math.max(ceiling.value, 0)) return ceiling.value
    if (value < -exactLimit.value) return -exactLimit.value
    return null
  }

  const clampIfPastCeiling = (event: Event, insertedText: string) => {
    const input = event.target
    if (!(input instanceof HTMLInputElement)) return
    const start = input.selectionStart ?? input.value.length
    const end = input.selectionEnd ?? input.value.length
    const value = valueOf(input.value.slice(0, start) + insertedText + input.value.slice(end))
    const bound = value === null ? null : boundPassedBy(value)
    if (bound === null) return
    event.preventDefault()
    event.stopPropagation()
    // Written here as well as through the model: a model PrimeVue updates only on blur can hold the bound already
    // while the field shows digits typed since, and setting it to the same value would not redraw the field.
    input.value = numberFormat.value.format(bound)
    setValue(bound)
  }

  const onKeypress = (event: KeyboardEvent) => {
    if (/^\d$/.test(event.key)) clampIfPastCeiling(event, event.key)
  }

  const onPaste = (event: ClipboardEvent) => {
    const pasted = event.clipboardData?.getData('text') ?? ''
    // PrimeVue reads a pasted exponent ("1e30") as the number it denotes, which its digits alone do not show.
    if (/\d\s*e/i.test(pasted)) {
      event.preventDefault()
      event.stopPropagation()
      return
    }
    clampIfPastCeiling(event, pasted)
  }

  return { onKeypress, onPaste }
}
