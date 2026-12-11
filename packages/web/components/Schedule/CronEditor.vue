<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-col gap-2">
      <span class="text-sm font-medium">{{ t('schedules.editor.repeat') }}</span>
      <SelectButton
        :model-value="preset"
        :options="presetOptions"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        :disabled="disabled"
        class="flex-wrap"
        :pt="{ pcToggleButton: { label: { class: 'whitespace-nowrap' } } }"
        @update:model-value="choosePreset"
      />
    </div>

    <div
      v-if="preset !== 'custom'"
      class="flex flex-wrap items-end gap-3"
    >
      <div
        v-if="preset === 'weekly'"
        class="flex flex-col gap-1"
      >
        <label
          id="schedule-weekday-label"
          for="schedule-weekday"
          class="text-sm font-medium"
        >{{ t('schedules.editor.weekday') }}</label>
        <Select
          id="schedule-weekday"
          :model-value="model.day_of_week"
          aria-labelledby="schedule-weekday-label"
          :options="weekdayOptions"
          option-label="label"
          option-value="value"
          :disabled="disabled"
          class="w-44"
          @update:model-value="(value: string) => update({ day_of_week: value })"
        />
      </div>
      <div
        v-if="preset !== 'hourly'"
        class="flex flex-col gap-1"
      >
        <label
          id="schedule-hour-label"
          for="schedule-hour"
          class="text-sm font-medium"
        >{{ t('schedules.editor.hour') }}</label>
        <Select
          id="schedule-hour"
          :model-value="model.hour"
          aria-labelledby="schedule-hour-label"
          :options="hourOptions"
          :disabled="disabled"
          class="w-24"
          @update:model-value="(value: string) => update({ hour: value })"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label
          id="schedule-minute-label"
          for="schedule-minute"
          class="text-sm font-medium"
        >{{ t(preset === 'hourly' ? 'schedules.editor.minute_past_the_hour' : 'schedules.editor.minute') }}</label>
        <Select
          id="schedule-minute"
          :model-value="model.minute"
          aria-labelledby="schedule-minute-label"
          :options="minuteOptions"
          :disabled="disabled"
          filter
          class="w-24"
          @update:model-value="(value: string) => update({ minute: value })"
        />
      </div>
    </div>

    <div
      v-else
      class="grid grid-cols-2 gap-3 sm:grid-cols-5"
    >
      <div
        v-for="position in POSITION_RANGES"
        :key="position.key"
      >
        <label
          :for="`cron-${position.key}`"
          class="mb-1 block text-sm font-medium"
        >{{ t(`lib.cron.${position.key}.label`) }}</label>
        <InputText
          :id="`cron-${position.key}`"
          :model-value="model[position.key]"
          :invalid="Boolean(errors[position.key])"
          :aria-invalid="Boolean(errors[position.key])"
          :disabled="disabled"
          class="w-full font-mono"
          @update:model-value="(value) => update({ [position.key]: (value ?? '').trim() })"
        />
        <small
          v-if="errors[position.key]"
          class="mt-1 block text-red-500"
        >{{ errors[position.key] }}</small>
        <small
          v-else
          class="mt-1 block text-surface-500"
        >{{ position.range }}</small>
      </div>
    </div>

    <div class="flex flex-col gap-1">
      <label
        id="schedule-timezone-label"
        for="schedule-timezone"
        class="text-sm font-medium"
      >{{ t('lib.cron.timezone.label') }}</label>
      <Select
        id="schedule-timezone"
        :model-value="model.timezone"
        aria-labelledby="schedule-timezone-label"
        :options="timezoneOptions"
        :placeholder="t('lib.cron.timezone.placeholder')"
        :disabled="disabled"
        filter
        class="w-full"
        @update:model-value="(value: string) => update({ timezone: value })"
      />
      <small class="text-surface-500">{{ t('lib.cron.timezone.help') }}</small>
    </div>

    <div class="rounded-lg bg-surface-100 p-3 text-sm dark:bg-surface-800">
      <p
        v-if="description"
        class="font-medium"
      >
        {{ description }}
      </p>
      <p
        v-else
        class="text-red-500"
      >
        {{ t('schedules.editor.not_valid') }}
      </p>
      <small class="text-surface-500">
        {{ t('lib.cron.expression') }} <code class="font-mono">{{ cronExpression(model) }}</code> · {{ model.timezone }}
      </small>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * Editor for a `CronSchedule`: presets for the common cases, the five positions for anything else, and a timezone.
 *
 * The value keeps the backend's own field names, so it goes to the API untouched. Opening a schedule picks the preset
 * its positions match, and falls back to the five positions when none does, so no schedule is ever rewritten by
 * being opened.
 */

import type { CronSchedule } from '@core/sdk/client'

type Preset = 'hourly' | 'daily' | 'weekdays' | 'weekly' | 'custom'

const model = defineModel<Required<CronSchedule>>({ required: true })
defineProps<{ disabled?: boolean }>()

const { t, locale } = useI18n()

const POSITION_RANGES: { key: CronPosition, range: string, min: number, max: number }[] = [
  { key: 'minute', range: '0-59', min: 0, max: 59 },
  { key: 'hour', range: '0-23', min: 0, max: 23 },
  { key: 'day_of_month', range: '1-31', min: 1, max: 31 },
  { key: 'month', range: '1-12', min: 1, max: 12 },
  { key: 'day_of_week', range: '0-6', min: 0, max: 6 },
]

// Deliberately permissive, as croniter accepts names, steps, lists and specials: this catches a blank position and a
// stray character, and leaves the grammar to the API, which refuses a malformed cron.
const ALLOWED_CHARACTERS = /^[0-9A-Za-z*,\-/?#]+$/

const presetOptions = computed(() =>
  (['hourly', 'daily', 'weekdays', 'weekly', 'custom'] as Preset[]).map(value => ({
    value,
    label: t(`schedules.editor.presets.${value}`),
  })),
)

const hourOptions = Array.from({ length: 24 }, (_, hour) => String(hour))
const minuteOptions = Array.from({ length: 60 }, (_, minute) => String(minute))
const weekdayValues = Array.from({ length: 7 }, (_, day) => String(day))

// Sunday is 0, as croniter and cronstrue read it. 4 January 1970 was a Sunday.
const weekdayOptions = computed(() =>
  Array.from({ length: 7 }, (_, day) => ({
    value: String(day),
    label: new Intl.DateTimeFormat(locale.value, { weekday: 'long', timeZone: 'UTC' }).format(Date.UTC(1970, 0, 4 + day)),
  })),
)

const timezoneOptions = computed<string[]>(() => {
  // Not every engine implements supportedValuesOf, and Chrome's list leaves out UTC, so the current zone and UTC are
  // always offered: a value missing from the options would show as unset.
  const supported = (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf
  return [...new Set([model.value.timezone, 'UTC', ...(supported ? supported('timeZone') : [])])]
})

// A preset is picked only when its dropdowns can show every value exactly: `08` or `75` stay in the custom positions,
// where they are visible and validated, instead of a dropdown that would show nothing.
const matchedPreset = (cron: CronSchedule): Preset => {
  const everyDay = cron.day_of_month === '*' && cron.month === '*'
  if (!everyDay || !minuteOptions.includes(cron.minute)) return 'custom'
  if (cron.hour === '*' && cron.day_of_week === '*') return 'hourly'
  if (!hourOptions.includes(cron.hour)) return 'custom'
  if (cron.day_of_week === '*') return 'daily'
  if (cron.day_of_week === '1-5') return 'weekdays'
  return weekdayValues.includes(cron.day_of_week) ? 'weekly' : 'custom'
}

// Chosen by hand only until the positions match a preset again; opening a schedule always shows what it is.
const customChosen = ref(matchedPreset(model.value) === 'custom')
const preset = computed<Preset>(() => (customChosen.value ? 'custom' : matchedPreset(model.value)))

const update = (changes: Partial<CronSchedule>) => {
  model.value = { ...model.value, ...changes }
}

const offeredOr = (options: string[], value: string, fallback: string) => (options.includes(value) ? value : fallback)

function choosePreset(next: Preset) {
  customChosen.value = next === 'custom'
  if (next === 'custom') return
  const minute = offeredOr(minuteOptions, model.value.minute, '0')
  const hour = offeredOr(hourOptions, model.value.hour, '8')
  const fixed = { minute, day_of_month: '*', month: '*' }
  const byPreset: Record<Exclude<Preset, 'custom'>, Partial<CronSchedule>> = {
    hourly: { ...fixed, hour: '*', day_of_week: '*' },
    daily: { ...fixed, hour, day_of_week: '*' },
    weekdays: { ...fixed, hour, day_of_week: '1-5' },
    weekly: { ...fixed, hour, day_of_week: offeredOr(weekdayValues, model.value.day_of_week, '1') },
  }
  update(byPreset[next])
}

const positionError = (position: { key: CronPosition, min: number, max: number }): string | undefined => {
  const value = model.value[position.key]
  if (!value) return t('lib.cron.errors.required')
  if (!ALLOWED_CHARACTERS.test(value)) return t('lib.cron.errors.invalid')
  // Only plain integers are range-checked; steps, ranges and names are left to the API.
  const outOfRange = value
    .split(',')
    .some(term => /^\d+$/.test(term) && (Number(term) < position.min || Number(term) > position.max))
  return outOfRange ? t('lib.cron.errors.range', { min: position.min, max: position.max }) : undefined
}

const errors = computed<Partial<Record<CronPosition, string>>>(() =>
  Object.fromEntries(
    POSITION_RANGES.map(position => [position.key, positionError(position)]).filter(([, message]) => message),
  ),
)

const description = computed(() => (Object.keys(errors.value).length ? null : describeCron(model.value, locale.value)))
</script>
