<template>
  <AutoComplete
    v-model="pickedOptions"
    :input-id="inputId"
    :aria-label="placeholder ?? t('lib.columnSelect.placeholder')"
    :suggestions="suggestions"
    option-label="label"
    :placeholder="placeholder ?? t('lib.columnSelect.placeholder')"
    multiple
    dropdown
    auto-option-focus
    force-selection
    class="w-full"
    @complete="suggest($event.query)"
  />
</template>

<script setup lang="ts">
import type { FormKitNode } from '@formkit/core'

/** A column as the select lists it: `label` is what the list shows, `value` the column name stored. */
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
// FormKit's label targets the node id, so the input takes that id to be the labelled field.
const inputId = computed(() => props.context.id ?? 'column-select')
const picked = computed<string[]>(() => props.context.value ?? [])
const pickedType = ref<string | null>(null)
const suggestions = ref<ColumnOption[]>([])

const typeColumns = computed<string[]>(() =>
  pickedType.value ? (props.context.columnsByType?.[pickedType.value] ?? []) : [],
)

const pickedOptions = computed<ColumnOption[]>({
  get: () => picked.value.map(column => ({ label: column, value: column })),
  set: (options: ColumnOption[]) => props.context.node.input(unique(options.map(option => option.value.trim()))),
})

function unique(columns: string[]): string[] {
  const seen = new Set<string>()
  return columns.filter((column) => {
    const key = column.toLocaleLowerCase()
    if (!column || seen.has(key)) return false
    seen.add(key)
    return true
  })
}

/**
 * The type's columns not yet picked that contain the typed text, and the typed text itself as a column of the
 * admin's own when no column has that name, so Enter always adds what was typed.
 */
function suggest(query: string) {
  const typed = query.trim()
  const needle = typed.toLocaleLowerCase()
  const taken = new Set(picked.value.map(column => column.toLocaleLowerCase()))
  const offered = typeColumns.value
    .filter(column => !taken.has(column.toLocaleLowerCase()) && column.toLocaleLowerCase().includes(needle))
    .map(column => ({ label: column, value: column }))
  const known = taken.has(needle) || typeColumns.value.some(column => column.toLocaleLowerCase() === needle)
  suggestions.value = typed && !known
    ? [...offered, { label: t('lib.columnSelect.add', { column: typed }), value: typed }]
    : offered
}

function sameColumns(first: string[], second: string[]): boolean {
  const key = (columns: string[]) => columns.map(column => column.toLocaleLowerCase()).sort().join('\n')
  return key(first) === key(second)
}

/**
 * A new type brings its columns, unless the admin already chose their own: columns still empty or still exactly
 * the previous type's are replaced, anything else is kept.
 */
function followType() {
  if (!props.context.typeRef) return
  const value = props.context.node.at(`$root.${props.context.typeRef}`)?.value
  const next = typeof value === 'string' && value ? value : null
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
  const value = props.context.typeRef ? props.context.node.at(`$root.${props.context.typeRef}`)?.value : null
  pickedType.value = typeof value === 'string' && value ? value : null
  rootNode = props.context.node.at('$root')
  receipt = rootNode?.on('commit', followType)
})

onUnmounted(() => {
  if (receipt) rootNode?.off(receipt)
})
</script>
