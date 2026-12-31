<template>
  <div class="flex flex-col gap-3 rounded-lg border border-surface-200 p-4 dark:border-surface-700">
    <div class="flex items-center justify-between">
      <span class="font-semibold">{{ t('role.usage_limits') }}</span>
      <div class="flex items-center gap-2">
        <label
          for="unlimited"
          class="text-sm"
        >{{ t('role.unlimited') }}</label>
        <ToggleSwitch
          v-model="isUnlimited"
          input-id="unlimited"
        />
      </div>
    </div>

    <div
      v-if="!isUnlimited"
      class="flex flex-col gap-3"
    >
      <table class="w-full text-sm">
        <colgroup>
          <col>
          <col class="w-24">
          <col class="w-24">
          <col class="w-12">
        </colgroup>
        <thead>
          <tr>
            <th class="py-2 text-start font-medium">
              <span class="flex items-center gap-1">
                {{ t('role.usage_pattern') }}
                <i
                  class="pi pi-question-circle text-surface-400"
                  @mouseenter="(e: Event) => patternHelp?.show(e)"
                  @mouseleave="() => patternHelp?.hide()"
                />
              </span>
              <Popover ref="patternHelp">
                <div class="text-sm font-normal">
                  <p class="mb-2">
                    {{ t('role.pattern_help_intro') }}
                  </p>
                  <ul class="flex flex-col gap-1">
                    <li class="whitespace-nowrap">
                      <Badge
                        value=">"
                        severity="secondary"
                        size="small"
                      /> — {{ t('role.pattern_help_all') }}
                    </li>
                    <li class="whitespace-nowrap">
                      <Badge
                        value="MyAgent.*"
                        severity="secondary"
                        size="small"
                      /> — {{ t('role.pattern_help_wildcard')
                      }}
                    </li>
                    <li class="whitespace-nowrap">
                      <Badge
                        value="MyAgent.prod"
                        severity="secondary"
                        size="small"
                      /> — {{
                        t('role.pattern_help_specific') }}
                    </li>
                  </ul>
                </div>
              </Popover>
            </th>
            <th class="py-2 text-start font-medium">
              {{ t('role.usage_limit_value') }}
            </th>
            <th class="py-2 text-start font-medium">
              {{ t('role.usage_period') }}
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(ul, index) in limits"
            :key="`${ul.pattern}-${ul.period}-${index}`"
            class="border-b border-surface-200 dark:border-surface-700"
          >
            <td class="py-2">
              <div class="flex items-center gap-2">
                <Badge
                  :value="ul.pattern"
                  severity="secondary"
                  class="border border-gray-400/30"
                />
                <small
                  v-if="ul.description"
                  class="text-surface-500 dark:text-surface-400"
                >
                  {{ ul.description }}
                </small>
              </div>
            </td>
            <td class="py-2">
              {{ ul.limit }} {{ t('role.calls_per') }}
            </td>
            <td class="py-2">
              {{ getPeriodLabel(ul.period) }}
            </td>
            <td class="py-2 text-end">
              <Button
                icon="pi pi-times"
                severity="secondary"
                variant="text"
                rounded
                size="small"
                @click="remove(ul.pattern, ul.period)"
              />
            </td>
          </tr>
        </tbody>
        <tfoot>
          <tr>
            <td class="py-2">
              <div class="flex items-center">
                <span
                  class="whitespace-nowrap rounded-l border border-r-0 border-surface-300 bg-surface-100 px-2 py-1.5 text-xs text-muted-color dark:border-surface-600 dark:bg-surface-800"
                >
                  {{ AGENT_PREFIX }}
                </span>
                <InputText
                  v-model="newPattern"
                  placeholder=">"
                  size="small"
                  class="w-full rounded-l-none"
                />
              </div>
            </td>
            <td class="py-2">
              <!-- Capture phase, so the ceiling clamps a digit before PrimeVue's own keypress and paste handlers insert it. -->
              <div
                @keypress.capture="onLimitKeypress"
                @paste.capture="onLimitPaste"
              >
                <InputNumber
                  v-model="newLimit"
                  :min="1"
                  :max="limitMaximum"
                  :max-fraction-digits="0"
                  :locale="numberLocale"
                  :placeholder="t('role.usage_limit_value')"
                  size="small"
                  class="w-full"
                />
              </div>
            </td>
            <td class="py-2">
              <select
                v-model="newPeriod"
                :aria-label="t('role.usage_period')"
                class="w-full rounded border border-surface-300 bg-surface-0 px-2 py-1.5 text-sm dark:border-surface-600 dark:bg-surface-900"
              >
                <option
                  v-for="opt in periodOptions"
                  :key="opt.value"
                  :value="opt.value"
                >
                  {{ opt.label }}
                </option>
              </select>
            </td>
            <td class="py-2 text-end">
              <Button
                type="button"
                icon="pi pi-plus"
                :label="t('role.add_button')"
                size="small"
                :disabled="!canAdd"
                @click="add"
              />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { UsageLimitDTOSchema } from '@core/sdk/client/schemas.gen'
import { useI18n } from 'vue-i18n'

import type { UsageLimitDTO } from '@core/sdk/client'

const { t } = useI18n()
const { numberLocale } = useNumberLocale()

const patternHelp = ref()
const AGENT_PREFIX = 'aihub.user.agent.'
const PERIOD_VALUES = ['1h', '1d', '7d', '1mo'] as const

const limits = defineModel<UsageLimitDTO[]>('limits', { required: true })

const isUnlimited = ref(limits.value.length === 0)

watch(isUnlimited, (val) => {
  if (val) {
    limits.value = []
  }
})

const periodOptions = computed(() =>
  PERIOD_VALUES.map(value => ({ value, label: t(`period.${value}`) })),
)

const getPeriodLabel = (period: string): string => t(`period.${period}`)

const newPattern = ref('>')
const newLimit = ref<number | null>(100)
const newPeriod = ref<string>('1d')

const limitMaximum = schemaMaximum(UsageLimitDTOSchema, 'limit')
const { onKeypress: onLimitKeypress, onPaste: onLimitPaste } = useNumberInputCeiling({
  maximum: () => limitMaximum,
  locale: () => numberLocale.value,
  maxFractionDigits: () => 0,
  setValue: (value) => {
    newLimit.value = value
  },
})

const canAdd = computed(() => {
  if (!newPattern.value || !newLimit.value || newLimit.value < 1 || !newPeriod.value) {
    return false
  }
  const fullPattern = `${AGENT_PREFIX}${newPattern.value}`
  return !limits.value.some(ul => ul.pattern === fullPattern && ul.period === newPeriod.value)
})

const add = () => {
  const limit = newLimit.value
  if (!canAdd.value || !limit) return
  const fullPattern = `${AGENT_PREFIX}${newPattern.value}`
  limits.value.push({ pattern: fullPattern, limit, period: newPeriod.value })
  newPattern.value = '>'
  newLimit.value = 100
  newPeriod.value = '1d'
}

const remove = (pattern: string, period: string) => {
  limits.value = limits.value.filter(ul => !(ul.pattern === pattern && ul.period === period))
}
</script>
