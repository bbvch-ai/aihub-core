<template>
  <div class="flex flex-col gap-1">
    <Select
      v-model="selectedType"
      :input-id="inputId"
      :aria-label="placeholder ?? t('lib.documentTypes.placeholder')"
      :options="typeOptions"
      option-label="displayName"
      option-value="value"
      option-disabled="disabled"
      :placeholder="placeholder ?? t('lib.documentTypes.placeholder')"
      :loading="isLoading"
      :disabled="collections.length === 0"
      class="w-full"
    />
    <small class="text-surface-500">
      {{ hint }}
    </small>
  </div>
</template>

<script setup lang="ts">
import { countDocumentTypes, getDatabases } from '@core/sdk/client'

import type { DatabaseDto, DocumentTypeCountDto } from '@core/sdk/client'
import type { FormKitNode } from '@formkit/core'

interface BucketNamespacePair {
  bucket_name: string
  namespace_name: string
}

/** One source of the profile's knowledge tool, as the form holds it. */
interface KnowledgeSource {
  vector_store?: {
    collection_name?: string
    index_namespaces?: string[]
    all_namespaces?: boolean
  }
}

/** A type the backend offers, already in the user's language, with the columns it fills in. */
interface TypeChoice {
  value: string
  label: string
  columns: string
}

interface TypeOption {
  value: string
  displayName: string
  disabled: boolean
}

interface DocumentTypeSelectProps {
  context: {
    node: {
      input: (value: string | null) => void
      at: (address: string) => FormKitNode | null | undefined
    }
    value?: string | null
    id?: string
    collectionsRef?: string
    columnsRef?: string
    options?: TypeChoice[]
    placeholder?: string
  }
}

const props = defineProps<DocumentTypeSelectProps>()
const { t } = useI18n()
const { tenantId } = useTenant()

const placeholder = computed(() => props.context.placeholder)
// FormKit's label targets the node id, so the select takes that id to be the labelled field.
const inputId = computed(() => props.context.id ?? 'document-type-select')
const choices = computed<TypeChoice[]>(() => props.context.options ?? [])

const collections = ref<BucketNamespacePair[]>([])
const counts = ref<DocumentTypeCountDto[]>([])
const isLoading = ref(false)
let collectionsKey = ''

const untypedCount = computed(() => counts.value.find(entry => entry.document_type === null)?.count ?? 0)

/**
 * Only the types ingestion found in the profile's collections are offered, since a profile can read nothing
 * else. A saved type no longer found there stays listed, disabled, so the admin sees why the profile reads nothing.
 */
const typeOptions = computed<TypeOption[]>(() => {
  const found = counts.value.filter(entry => entry.document_type !== null)
  const options = found.flatMap((entry) => {
    const choice = choices.value.find(candidate => candidate.value === entry.document_type)
    return choice ? [{ value: choice.value, displayName: `${choice.label} (${entry.count})`, disabled: false }] : []
  })
  const saved = props.context.value
  if (saved && !options.some(option => option.value === saved)) {
    const label = choices.value.find(candidate => candidate.value === saved)?.label ?? saved
    options.push({ value: saved, displayName: t('lib.documentTypes.notFound', { type: label }), disabled: true })
  }
  return options
})

const selectedType = computed({
  get: () => props.context.value ?? null,
  set: (value: string | null) => {
    const previous = props.context.value ?? null
    props.context.node.input(value)
    fillColumns(previous, value)
  },
})

const hint = computed(() => {
  if (collections.value.length === 0) return t('lib.documentTypes.noCollections')
  if (!isLoading.value && typeOptions.value.length === 0) return t('lib.documentTypes.empty')
  if (untypedCount.value > 0) return t('lib.documentTypes.untyped', { count: untypedCount.value })
  return t('lib.documentTypes.help')
})

/**
 * A new type brings its default columns, unless the admin already wrote their own: columns still empty or still
 * the previous type's defaults are replaced, anything else is kept.
 */
function fillColumns(previous: string | null, next: string | null) {
  if (!props.context.columnsRef || !next) return
  const columnsNode = props.context.node.at(`$root.${props.context.columnsRef}`)
  if (!columnsNode) return
  const written = String(columnsNode.value ?? '').trim()
  const previousDefaults = choices.value.find(choice => choice.value === previous)?.columns ?? ''
  if (written && written !== previousDefaults) return
  columnsNode.input(choices.value.find(choice => choice.value === next)?.columns ?? '')
}

function pairsOf(sources: KnowledgeSource[], databases: DatabaseDto[]): BucketNamespacePair[] {
  return sources.flatMap((source) => {
    const store = source?.vector_store
    const database = store?.collection_name
    if (!database) return []
    const namespaces = store?.all_namespaces
      ? (databases.find(entry => entry.name === database)?.namespaces ?? []).map(namespace => namespace.name)
      : (store?.index_namespaces ?? [])
    return namespaces.map(namespace => ({ bucket_name: database, namespace_name: namespace }))
  })
}

async function loadCounts(sources: KnowledgeSource[]) {
  isLoading.value = true
  try {
    const needsDatabases = sources.some(source => source?.vector_store?.all_namespaces)
    const databases = needsDatabases
      ? await getDatabases({ composable: '$fetch', path: { tenant_id: tenantId.value! } })
      : []
    collections.value = pairsOf(sources, databases)
    counts.value = collections.value.length === 0
      ? []
      : await countDocumentTypes({
          composable: '$fetch',
          path: { tenant_id: tenantId.value! },
          body: { collections: collections.value },
        })
  }
  catch (error) {
    console.error('Failed to count the document types of the profile\'s collections:', error)
    counts.value = []
  }
  finally {
    isLoading.value = false
  }
}

/**
 * The path arrives relative to the form root and is anchored here: FormKit compiles a schema string beginning with
 * `$` as an expression, so a path shipped as `$root.…` would reach this component as `undefined`. A list such as the
 * knowledge sources is rendered by Repeater.vue outside the FormKit tree; only its rows register on the root, as
 * `__validate__<last path segment>__<row>`, so they are read from there.
 */
function readSources(path: string): KnowledgeSource[] {
  const root = props.context.node.at('$root')
  const direct = root?.at(path)?.value
  if (Array.isArray(direct)) return direct as KnowledgeSource[]
  const rowPrefix = `__validate__${path.split('.').pop()}__`
  return (root?.children ?? [])
    .filter(child => String(child.name).startsWith(rowPrefix))
    .map(child => child.value as KnowledgeSource)
}

function syncCollections() {
  if (!props.context.collectionsRef) return
  const sources = readSources(props.context.collectionsRef)
  const key = JSON.stringify(sources)
  if (key === collectionsKey) return
  collectionsKey = key
  void loadCounts(sources)
}

// The collections live in another group of the form, and FormKit node values are not Vue reactive, so the root
// committing is the dependable signal; comparing first keeps re-reading on every commit cheap.
let rootNode: FormKitNode | null | undefined
let receipt: string | undefined
onMounted(() => {
  syncCollections()
  rootNode = props.context.node.at('$root')
  receipt = rootNode?.on('commit', syncCollections)
})

onUnmounted(() => {
  if (receipt) rootNode?.off(receipt)
})
</script>
