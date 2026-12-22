<template>
  <MultiSelect
    v-model="pickedColumns"
    :input-id="inputId"
    :aria-label="placeholder ?? t('lib.columnSelect.placeholder')"
    :options="options"
    option-label="label"
    option-value="value"
    :placeholder="placeholder ?? t('lib.columnSelect.placeholder')"
    :filter-placeholder="t('lib.columnSelect.filter')"
    display="chip"
    filter
    auto-option-focus
    reset-filter-on-hide
    class="w-full min-w-0 max-w-full"
    @filter="typed = $event.value"
  />
</template>

<script setup lang="ts">
import type { FormKitNode } from '@formkit/core'

/** A column as the list shows it: `label` is what is shown, `value` the column name stored. */
interface ColumnOption {
  label: string
  value: string
}

interface ColumnSelectProps {
  context: {
    node: {
      input: (value: string[]) => void
      at: (address: string) => FormKitNode | null | undefined
    }
    value?: string[] | null
    id?: string
    typeRef?: string
    columnsByType?: Record<string, string[]>
    placeholder?: string
  }
}

const props = defineProps<ColumnSelectProps>()
const { t } = useI18n()

const placeholder = computed(() => props.context.placeholder)
// FormKit's label targets the node id, so the select takes that id to be the labelled field.
const inputId = computed(() => props.context.id ?? 'column-select')
const picked = computed<string[]>(() => props.context.value ?? [])
const pickedType = ref<string | null>(null)
const typed = ref('')

const typeColumns = computed<string[]>(() =>
  pickedType.value ? (props.context.columnsByType?.[pickedType.value] ?? []) : [],
)

function keyOf(column: string): string {
  return column.trim().toLocaleLowerCase()
}

/**
 * The type's columns, then the admin's own already picked, then what is typed in the search box as a column to add
 * when no column has that name. Its label contains the typed text, so the search keeps it listed and focused, and
 * Enter adds it.
 */
const options = computed<ColumnOption[]>(() => {
  const listed = new Map<string, ColumnOption>()
  for (const column of [...typeColumns.value, ...picked.value]) {
    if (!listed.has(keyOf(column))) listed.set(keyOf(column), { label: column, value: column })
  }
  const name = typed.value.trim()
  if (name && !listed.has(keyOf(name)))
    listed.set(keyOf(name), { label: t('lib.columnSelect.add', { column: name }), value: name })
  return [...listed.values()]
})

const pickedColumns = computed<string[]>({
  get: () => picked.value,
  set: (columns: string[]) => {
    const seen = new Set<string>()
    props.context.node.input(columns.map(column => column.trim()).filter((column) => {
      if (!column || seen.has(keyOf(column))) return false
      seen.add(keyOf(column))
      return true
    }))
  },
})

function sameColumns(first: string[], second: string[]): boolean {
  const key = (columns: string[]) => columns.map(keyOf).sort((left, right) => left.localeCompare(right)).join('\n')
  return key(first) === key(second)
}

function readType(): string | null {
  const value = props.context.typeRef ? props.context.node.at(`$root.${props.context.typeRef}`)?.value : null
  return typeof value === 'string' && value ? value : null
}

/**
 * A new type brings its columns, unless the admin already chose their own: columns still empty or still exactly
 * the previous type's are replaced, anything else is kept.
 */
function followType() {
  const next = readType()
  if (next === pickedType.value) return
  const previousColumns = typeColumns.value
  pickedType.value = next
  if (!next) return
  if (picked.value.length === 0 || sameColumns(picked.value, previousColumns))
    props.context.node.input([...typeColumns.value])
}

// The type lives in another field, and FormKit node values are not Vue reactive, so the root committing is the
// dependable signal. On mount only the current type is noted: a saved profile's columns stay as they were saved.
let rootNode: FormKitNode | null | undefined
let receipt: string | undefined
onMounted(() => {
  pickedType.value = readType()
  rootNode = props.context.node.at('$root')
  receipt = rootNode?.on('commit', followType)
})

onUnmounted(() => {
  if (receipt) rootNode?.off(receipt)
})
</script>

<style scoped>
/* PrimeVue keeps the chips on one line and the field grows past the form; a profile holds a dozen columns, so they
   wrap onto new lines inside the field instead. */
:deep(.p-multiselect-label-container) {
  min-width: 0;
}

:deep(.p-multiselect-label) {
  flex-wrap: wrap;
  white-space: normal;
}
</style>
