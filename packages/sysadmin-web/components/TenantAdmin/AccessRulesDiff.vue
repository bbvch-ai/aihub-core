<template>
  <div class="overflow-hidden rounded-lg border border-surface-200 font-mono text-xs dark:border-surface-700">
    <div class="grid grid-cols-2 border-b border-surface-200 bg-surface-50 font-sans text-xs text-surface-500 dark:border-surface-700 dark:bg-surface-800 dark:text-surface-400">
      <span class="px-3 py-1.5">{{ t('tenant_admin.access_rules_transfer.now') }}</span>
      <span class="border-l border-surface-200 px-3 py-1.5 dark:border-surface-700">{{ t('tenant_admin.access_rules_transfer.after_import') }}</span>
    </div>
    <p
      v-if="!blocks.length"
      class="px-3 py-2 font-sans text-surface-500"
    >
      {{ t('tenant_admin.access_rules_transfer.no_rules') }}
    </p>
    <template
      v-for="block in blocks"
      :key="block.key"
    >
      <button
        v-if="block.folded"
        type="button"
        class="w-full bg-surface-50 px-3 py-1 text-left font-sans text-primary-600 hover:bg-surface-100 dark:bg-surface-800 dark:text-primary-400"
        @click="expanded = true"
      >
        {{ t('tenant_admin.access_rules_transfer.unchanged_rules', { count: block.rules.length }) }}
      </button>
      <template v-else>
        <div
          v-for="line in block.lines"
          :key="line.key"
          class="grid grid-cols-2"
        >
          <span
            class="truncate px-3 py-0.5"
            :class="line.kind === 'removed' ? 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300' : ''"
          >{{ leftText(line) }}</span>
          <span
            class="truncate border-l border-surface-200 px-3 py-0.5 dark:border-surface-700"
            :class="line.kind === 'added' ? 'bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300' : ''"
          >{{ rightText(line) }}</span>
        </div>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
type DiffLine = { key: string, rule: string, kind: 'kept' | 'added' | 'removed' }
type DiffBlock = { key: string, folded: boolean, rules: string[], lines: DiffLine[] }

const FOLD_AFTER = 3

const props = defineProps<{ currentRules: string[], afterRules: string[] }>()

const { t } = useI18n()
const expanded = ref(false)

watch(() => props.currentRules, () => {
  expanded.value = false
})

const leftText = (line: DiffLine): string => {
  if (line.kind === 'removed') return `− ${line.rule}`
  return line.kind === 'kept' ? line.rule : ''
}
const rightText = (line: DiffLine): string => {
  if (line.kind === 'added') return `+ ${line.rule}`
  return line.kind === 'kept' ? line.rule : ''
}

const lines = computed<DiffLine[]>(() => {
  const after = new Set(props.afterRules)
  const current = new Set(props.currentRules)
  return [
    ...props.currentRules.map(rule => ({ key: `c:${rule}`, rule, kind: after.has(rule) ? 'kept' as const : 'removed' as const })),
    ...props.afterRules.filter(rule => !current.has(rule)).map(rule => ({ key: `a:${rule}`, rule, kind: 'added' as const })),
  ]
})

// Like a code diff viewer, long runs of unchanged rules fold so the changes stay in view.
const blocks = computed<DiffBlock[]>(() => {
  const result: DiffBlock[] = []
  for (const line of lines.value) {
    const last = result.at(-1)
    const kept = line.kind === 'kept'
    if (last && (last.lines[0]?.kind === 'kept') === kept) last.lines.push(line)
    else result.push({ key: line.key, folded: false, rules: [], lines: [line] })
  }
  return result.map(block => ({
    ...block,
    rules: block.lines.map(line => line.rule),
    folded: !expanded.value && block.lines[0]?.kind === 'kept' && block.lines.length > FOLD_AFTER,
  }))
})
</script>
