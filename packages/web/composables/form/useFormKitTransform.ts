import type { FormKitSchemaNode } from '@formkit/core'

export interface RepeaterConfig {
  name: string
  path: string // Full path for nested data access (e.g., "few_shot.few_shot_examples")
  label?: string
  help?: string
  addLabel?: string
  childrenSchema: FormKitSchemaNode[]
  // Seeded default for a freshly added item. `childrenSchema` is transformed and has its
  // `value` defaults stripped (see EXCLUDED_FIELDS), so a new item must be cloned from this
  // instead of `{}` — otherwise fields like "documents to retrieve" render empty.
  defaultItem: Record<string, unknown>
  min?: number
  max?: number
  // Data paths of the "Enable X" toggles of the nullable groups the repeater sits in. A repeater is
  // rendered outside its group, so it is shown only while every one of them is on.
  enabledBy: string[]
}

export interface GroupConfig {
  name: string
  label?: string
  schema: FormKitSchemaNode[]
}

export interface CategorizedElements {
  simpleElements: FormElement[]
  groupElements: FormElement[]
  repeaterElements: FormElement[]
}

export type FormElement = Record<string, unknown>

/**
 * Reads a nested array from an object using a dot-separated path. Pure read: never
 * mutates `obj` (it is called from a render-time `:model-value` getter, where a write
 * into reactive form data would trigger a recursive render loop). Returns an empty array
 * when any path segment is missing or the value is not an array.
 */
export function getNestedValue(
  obj: Record<string, unknown>,
  path: string,
): Record<string, unknown>[] {
  const parts = path.split('.')
  let current: unknown = obj

  for (let i = 0; i < parts.length - 1; i++) {
    if (!current || typeof current !== 'object') return []
    current = (current as Record<string, unknown>)[parts[i]]
  }

  if (!current || typeof current !== 'object') return []
  const value = (current as Record<string, unknown>)[parts.at(-1)!]
  return Array.isArray(value) ? value as Record<string, unknown>[] : []
}

/**
 * Sets a nested array value in an object using a dot-separated path.
 * Creates intermediate objects if they don't exist.
 */
export function setNestedValue(
  obj: Record<string, unknown>,
  path: string,
  value: Record<string, unknown>[],
): void {
  const parts = path.split('.')
  let current: Record<string, unknown> = obj

  for (let i = 0; i < parts.length - 1; i++) {
    const key = parts[i]
    current[key] ??= {}
    current = current[key] as Record<string, unknown>
  }

  current[parts[parts.length - 1]] = value
}

/**
 * Gets the FormKit type from an element, checking both 'formkit' and '$formkit' properties.
 */
export function getFormkitType(element: FormElement): unknown {
  return element.formkit || element.$formkit
}

/**
 * Wraps a FormKit schema node in a fieldset with a legend label.
 * Optionally applies a condition to the fieldset wrapper.
 */
export function wrapInFieldset(
  label: string,
  node: FormKitSchemaNode,
  condition?: string,
  key?: string,
): FormKitSchemaNode[] {
  const fieldset: Record<string, unknown> = {
    $el: 'fieldset',
    attrs: { class: 'formkit-group-fieldset' },
    children: [
      {
        $el: 'legend',
        attrs: { class: 'text-sm font-semibold px-2 text-surface-700 dark:text-surface-300' },
        children: label,
      },
      node,
    ],
  }

  // Apply condition to fieldset wrapper so the entire section hides
  if (condition) {
    fieldset.if = condition
  }

  // Add key to prevent Vue from reusing DOM elements between conditional fieldsets
  if (key) {
    fieldset.key = key
  }

  return [fieldset] as FormKitSchemaNode[]
}

/**
 * Gets a localized string from a value that may be a string or a locale object.
 */
export function getLocalizedString(value: unknown, locale: string): string | undefined {
  if (!value) return undefined
  if (typeof value === 'string') return value
  if (typeof value === 'object') {
    const localeObj = value as Record<string, string>
    return localeObj[locale] || localeObj.en || Object.values(localeObj)[0]
  }
  return String(value)
}

export interface TransformOptions {
  locale?: string
  labelTransform?: (label: string) => string
  optionsResolver?: (element: FormElement) => unknown[] | undefined
  // Resolves a frontend-only warning for an element. The backend form schema carries no
  // warning of its own, so notices about known platform issues are attached here.
  fieldWarning?: (element: FormElement) => string | undefined
}

/**
 * Warning notice rendered next to a field, styled like a `Message severity="warn"
 * variant="simple"` (see `.formkit-field-warning` in FormKit/DynamicConfiguration.vue).
 * A plain `$el` node rather than `$cmp: 'Message'`: PrimeVue components are auto-imported
 * per component, so FormKitSchema cannot resolve them by name.
 */
function buildFieldWarningNode(element: FormElement, text: string): FormKitSchemaNode {
  const base = (element.id as string | undefined) ?? (element.name as string)
  return {
    $el: 'div',
    key: `${base}__warning`,
    attrs: { class: 'formkit-field-warning' },
    children: [
      { $el: 'i', attrs: { class: 'pi pi-exclamation-triangle' } },
      { $el: 'span', children: text },
    ],
  } as unknown as FormKitSchemaNode
}

/**
 * Places the warning directly under the "Enable X" toggle for a nullable element — the
 * toggle stays mounted when the section is switched off, so the warning remains readable
 * before the user opts in. Non-nullable elements get it above their own node.
 */
function withFieldWarning(
  nodes: FormKitSchemaNode | FormKitSchemaNode[],
  warning: FormKitSchemaNode | undefined,
  afterToggle: boolean,
): FormKitSchemaNode | FormKitSchemaNode[] {
  if (!warning) return nodes
  const nodeArray = Array.isArray(nodes) ? nodes : [nodes]
  return afterToggle ? [nodeArray[0], warning, ...nodeArray.slice(1)] : [warning, ...nodeArray]
}

function createGroupNode(
  element: FormElement,
  children: FormKitSchemaNode[],
  label: string | undefined,
): FormKitSchemaNode | FormKitSchemaNode[] {
  const groupNode: Record<string, unknown> = {
    $formkit: 'group',
    name: element.name as string,
    children,
    // Keep the group's data in the form context if its `if:` condition (or its
    // wrapping fieldset's) flips false — without preserve, an unmounted group
    // drops every nested value.
    preserve: true,
  }

  // Preserve id for $get() references in conditionals
  if (element.id) groupNode.id = element.id

  // Add key for Vue to prevent DOM reuse between conditional groups
  // This is critical when sibling groups have fields with the same names
  groupNode.key = element.id || element.name

  const condition = element.if as string | undefined
  const key = (element.id || element.name) as string | undefined

  // When wrapped in fieldset, apply condition to fieldset (outer wrapper)
  // Otherwise apply to the group itself
  if (label) {
    return wrapInFieldset(label, groupNode as FormKitSchemaNode, condition, key)
  }

  if (condition) groupNode.if = condition
  return groupNode as FormKitSchemaNode
}

function resolveElementOptions(
  element: FormElement,
  optionsResolver?: (element: FormElement) => unknown[] | undefined,
): unknown[] | undefined {
  if (optionsResolver) {
    return optionsResolver(element)
  }
  return element.options as unknown[] | undefined
}

function buildLocaleInputProperties(
  element: FormElement,
  label: string | undefined,
  locale: string,
): Record<string, unknown> {
  // `preserve: true` keeps the input's value in the form context when an `if:`
  // condition (nullable toggle or backend-supplied `condition_if`) unmounts it.
  const cleanNode: Record<string, unknown> = { $formkit: 'localeInput', preserve: true }

  if (element.name) cleanNode.name = element.name
  if (label) cleanNode.label = label

  // Preserve id for $get() references in conditionals
  if (element.id) cleanNode.id = element.id

  // Stable key prevents Vue from reusing this DOM node across sibling schema entries
  // (critical when conditional `if:` siblings mount/unmount around it). `element.id`
  // is auto-assigned per FormkitElement and `element.name` is FormKit-unique within
  // a group by construction, so collisions cannot occur via this fallback chain.
  cleanNode.key = (element.id as string | undefined) ?? (element.name as string)

  // Preserve conditional visibility (FormKit uses 'if' for schema conditionals)
  if (element.if) cleanNode.if = element.if

  const help = getLocalizedString(element.help, locale)
  if (help) cleanNode.help = help

  // For localeInput, pass placeholder as full LocaleString object (not localized)
  if (element.placeholder) cleanNode.placeholder = element.placeholder

  // Pass inputType and rows props (support both camelCase and snake_case for backwards compatibility)
  const inputType = element.inputType || element.input_type
  if (inputType) cleanNode.inputType = inputType
  if (element.rows !== undefined) cleanNode.rows = element.rows
  if (element.maxLength) cleanNode.maxLength = element.maxLength

  if (element.validation) cleanNode.validation = element.validation

  return cleanNode
}

// Fields that should be excluded from passthrough (internal markers, already handled, or need transformation)
const EXCLUDED_FIELDS = new Set([
  'is_formkit_element', // Internal marker
  'formkit', // Handled separately as $formkit
  '$formkit', // Handled separately
  'label', // Transformed via getLocalizedString
  'help', // Transformed via getLocalizedString
  'placeholder', // Transformed via getLocalizedString
  'children', // Handled separately for recursion
  'nullable', // Wrapper-level signal for the transform; never a FormKit/PrimeVue prop
  'defaultEnabled', // Wrapper-level signal (initial nullable-toggle state); never a FormKit prop
  'default_enabled', // snake_case form of the above
  'toggleLabel', // Rendered on the synthetic nullable toggle, never on the element itself
  'toggleHelp', // Rendered on the synthetic nullable toggle, never on the element itself
  // Backend serialises the Pydantic default into element.value (form duality). FormKit pushes
  // schema `value` up to the parent v-model on input registration, which would clobber the
  // loaded data with the backend default. Defaults belong in data, seeded via seedFormDefaults.
  'value',
])

function buildNodeProperties(
  element: FormElement,
  formkitType: unknown,
  label: string | undefined,
  locale: string,
  optionsResolver?: (element: FormElement) => unknown[] | undefined,
): Record<string, unknown> {
  // Handle localeInput specially
  if (formkitType === 'localeInput') {
    return buildLocaleInputProperties(element, label, locale)
  }

  // Markup, not an input: an `$el` element carries no formkit type, and giving it one anyway
  // emitted `$formkit: undefined` alongside the tag, which FormKit rendered as an empty box.
  const tag = element.$el ?? element.el
  if (!formkitType && tag) {
    const markup: Record<string, unknown> = { $el: tag as string }
    if (element.attrs) markup.attrs = element.attrs
    return markup
  }

  // `preserve: true` keeps the input's value in the form context when an `if:`
  // condition (nullable toggle or backend-supplied `condition_if`) unmounts it.
  const cleanNode: Record<string, unknown> = { $formkit: formkitType, preserve: true }

  // Pass through all properties except excluded ones
  for (const [key, value] of Object.entries(element)) {
    if (EXCLUDED_FIELDS.has(key)) continue
    if (value === undefined || value === null) continue
    cleanNode[key] = value
  }

  // Apply transformations for localized fields
  if (label) cleanNode.label = label

  const help = getLocalizedString(element.help, locale)
  if (help) cleanNode.help = help

  const placeholder = getLocalizedString(element.placeholder, locale)
  if (placeholder) cleanNode.placeholder = placeholder

  // Resolve options if resolver provided
  const options = resolveElementOptions(element, optionsResolver)
  if (options) cleanNode.options = options

  // Stable key prevents Vue from reusing this DOM node across sibling schema entries
  // (critical when conditional `if:` siblings mount/unmount around it). `element.id`
  // is auto-assigned per FormkitElement and `element.name` is FormKit-unique within
  // a group by construction, so collisions cannot occur via this fallback chain.
  cleanNode.key = (element.id as string | undefined) ?? (element.name as string)

  return cleanNode
}

/**
 * Builds the toggle name used to gate a nullable form element.
 */
export function nullableToggleName(fieldName: string): string {
  return `__${fieldName}__enabled`
}

/**
 * Builds a unique FormKit input id for the synthetic toggle that gates a nullable element.
 * Uses the element's existing id (backend ref) when available so the id is unique across
 * the whole form schema; falls back to the field name. Dots are replaced because FormKit
 * `$get()` lookups expect slug-style ids.
 */
function nullableToggleId(element: FormElement): string {
  const base = (element.id as string | undefined) ?? (element.name as string)
  return `${base.replace(/\./g, '__')}__enabled_toggle`
}

/**
 * Combines a synthetic toggle condition with any existing condition_if.
 *
 * The `$` on every `$get(...)` must survive. `$:` marks the string as an expression; it does not put the
 * references inside it into scope. Stripping their `$` made FormKit's compiler see a bare `get`, which it
 * treats as a literal rather than a provided function — the expression then evaluated to the truthy string
 * `"0{[nativecode]}.value"`, so a gated field rendered unconditionally and neither checkbox could hide it.
 */
function combineConditions(toggleCondition: string, existing: string | undefined): string {
  if (!existing) return toggleCondition
  const existingExpression = existing.startsWith('$:') ? existing.slice(2).trim() : existing
  return `$: ${toggleCondition} && (${existingExpression})`
}

/**
 * The toggle inherits the element's own `condition_if` so it disappears with the section it belongs to.
 * Without this, a nullable field gated on a sibling checkbox (e.g. the memory model, which only applies
 * while memory storage is on) would hide its input but leave a stray "Enable X" checkbox behind.
 * The element's nullable-toggle condition is deliberately NOT inherited — that is the condition this very
 * node controls.
 */
function buildNullableToggleNode(
  element: FormElement,
  label: string | undefined,
  help: string | undefined,
  toggleId: string | undefined,
  locale: string,
): Record<string, unknown> {
  const fieldName = element.name as string
  const gatingCondition = element.if as string | undefined
  const toggleLabel = getLocalizedString(element.toggleLabel, locale) ?? (label ? `Enable ${label}` : 'Enable')
  const toggleHelp = getLocalizedString(element.toggleHelp, locale) ?? help
  return {
    $formkit: 'primeCheckbox',
    // `preserve: true` for the same reason the gated input itself carries it: when this toggle's own
    // condition unmounts it, FormKit would otherwise drop `__<field>__enabled` from the group data, and the
    // state seeded from the saved value is lost — an already-configured field then remounts reading "off".
    preserve: true,
    name: nullableToggleName(fieldName),
    // Repeater rows share one schema object, so a fixed id would register every row's toggle under the
    // same key in FormKit's single global node registry. Those rows pass no id and let FormKit assign a
    // unique one per instance; they gate on row data instead of `$get`, so nothing looks the id up.
    ...(toggleId ? { id: toggleId } : {}),
    key: toggleId ?? nullableToggleName(fieldName),
    label: toggleLabel,
    ...(toggleHelp ? { help: toggleHelp } : {}),
    ...(gatingCondition ? { if: gatingCondition } : {}),
    binary: true,
  }
}

/**
 * `help` is only supplied for groups: a group's own node renders no help, so the toggle is the
 * only place to hang it. Nullable leaves already render their help on the input itself — passing
 * it here too would print the same sentence twice. An element's own `toggleHelp` is meant for the
 * toggle alone, so it is rendered there for leaves and groups alike.
 */
function applyNullableToggle(
  element: FormElement,
  baseNode: FormKitSchemaNode | FormKitSchemaNode[],
  label: string | undefined,
  toggleId: string | undefined,
  locale: string,
  help?: string,
): FormKitSchemaNode[] {
  const nodeArray = Array.isArray(baseNode) ? baseNode : [baseNode]
  return [buildNullableToggleNode(element, label, help, toggleId, locale) as FormKitSchemaNode, ...nodeArray]
}

function gateElement(element: FormElement, toggleCondition: string): FormElement {
  return { ...element, if: combineConditions(toggleCondition, element.if as string | undefined) }
}

/**
 * Transforms a form element to a FormKit schema node.
 * Handles groups specially by wrapping them in fieldsets when they have labels.
 * Skips repeater elements (they are handled separately).
 */
/**
 * Transforms an element's children, letting text through untouched.
 *
 * A child may be prose rather than another element — `$el` nodes carry their content that way and
 * the schema takes a bare string there (see `buildFieldWarningNode`). Recursing into a string
 * yielded nothing, so an element declaring text rendered as an empty tag.
 */
function transformChildren(
  children: unknown,
  transform: (child: FormElement) => FormKitSchemaNode | FormKitSchemaNode[],
): FormKitSchemaNode[] {
  if (!children) return []
  const list = Array.isArray(children) ? children : [children]
  return list.flatMap(child => (typeof child === 'string' ? child : transform(child as FormElement))) as FormKitSchemaNode[]
}

function transformGroupToSchema(
  element: FormElement,
  children: FormKitSchemaNode[],
  label: string | undefined,
  locale: string,
  warningNode: FormKitSchemaNode | undefined,
): FormKitSchemaNode | FormKitSchemaNode[] {
  const isNullable = element.nullable === true
  // A group whose fields are all repeaters (rendered on their own) or fixed by the backend
  // would show only its heading, an empty wizard step. Its values still live in the form
  // data, which the repeaters write to directly.
  if (!isNullable && children.length === 0) return []
  if (!isNullable) return withFieldWarning(createGroupNode(element, children, label), warningNode, false)
  const toggleId = nullableToggleId(element)
  const groupNode = createGroupNode(gateElement(element, `$get(${toggleId}).value`), children, label)
  const toggledNodes = applyNullableToggle(
    element, groupNode, label, toggleId, locale, getLocalizedString(element.help, locale),
  )
  return withFieldWarning(toggledNodes, warningNode, true)
}

export function transformElementToSchema(
  element: FormElement,
  options: TransformOptions = {},
): FormKitSchemaNode | FormKitSchemaNode[] {
  if (!element) return []

  const formkitType = getFormkitType(element)
  if (formkitType === 'repeater') return []

  const { locale = 'en', labelTransform, optionsResolver, fieldWarning } = options

  const children = transformChildren(element.children, child => transformElementToSchema(child, options))

  let label = getLocalizedString(element.label, locale)
  if (label && labelTransform) {
    label = labelTransform(label)
  }

  const isNullable = element.nullable === true
  const toggleId = isNullable ? nullableToggleId(element) : undefined
  const toggleCondition = isNullable ? `$get(${toggleId}).value` : undefined

  const warningText = fieldWarning?.(element)
  const warningNode = warningText ? buildFieldWarningNode(element, warningText) : undefined

  if (formkitType === 'group') {
    return transformGroupToSchema(element, children, label, locale, warningNode)
  }

  const cleanNode = buildNodeProperties(element, formkitType, label, locale, optionsResolver)
  if (children.length > 0) cleanNode.children = children
  if (isNullable) {
    cleanNode.if = combineConditions(toggleCondition!, element.if as string | undefined)
    const toggledNodes = applyNullableToggle(element, cleanNode as FormKitSchemaNode, label, toggleId, locale)
    return withFieldWarning(toggledNodes, warningNode, true)
  }

  return withFieldWarning(cleanNode as FormKitSchemaNode, warningNode, false)
}

function buildLeafNodeForRepeater(
  element: FormElement,
  formkitType: unknown,
  label: string | undefined,
  locale: string,
  children: FormKitSchemaNode[],
): Record<string, unknown> {
  if (formkitType === 'localeInput') {
    return buildLocaleInputProperties(element, label, locale)
  }

  const cleanNode: Record<string, unknown> = { $formkit: formkitType, preserve: true }
  for (const [key, value] of Object.entries(element)) {
    if (EXCLUDED_FIELDS.has(key)) continue
    if (value === undefined || value === null) continue
    cleanNode[key] = value
  }
  if (label) cleanNode.label = label
  const help = getLocalizedString(element.help, locale)
  if (help) cleanNode.help = help
  if (children.length > 0) cleanNode.children = children
  cleanNode.key = (element.id as string | undefined) ?? (element.name as string)
  return cleanNode
}

/**
 * Transforms a form element for use inside a repeater's children schema.
 *
 * A nullable element here gates on its own row's data (`$__<field>__enabled`) rather than on
 * `$get(<id>).value` as it does outside a repeater. Every row renders the one shared
 * `childrenSchema` object, so a schema-level id is the same string in all of them — and FormKit
 * resolves `$get` through a single global registry keyed by that id, which holds one node for the
 * whole repeater (the last row to mount; a row unmounting deletes the key outright). The gate then
 * answered for an arbitrary row instead of the one whose checkbox was clicked, so ticking "Enable X"
 * mounted nothing. A data reference resolves against the `:data="modelValue[index]"` each row is
 * rendered with, which is per row by construction. `dataPath` is the dotted prefix of the enclosing
 * groups, since a nested group's toggle is seeded inside that group's object, not at the row root.
 */
export function transformElementForRepeater(
  element: FormElement,
  locale = 'en',
  dataPath = '',
): FormKitSchemaNode | FormKitSchemaNode[] {
  if (!element) return []

  const formkitType = getFormkitType(element)
  const childPath = formkitType === 'group' ? `${dataPath}${element.name as string}.` : dataPath
  const children = (element.children as FormElement[] || []).flatMap(
    child => transformElementForRepeater(child, locale, childPath),
  ) as FormKitSchemaNode[]

  const label = getLocalizedString(element.label, locale)
  const isNullable = element.nullable === true
  const toggleCondition = isNullable
    ? `$${dataPath}${nullableToggleName(element.name as string)}`
    : undefined

  if (formkitType === 'group') {
    const gatedElement = isNullable ? gateElement(element, toggleCondition!) : element
    const groupNode = createGroupNode(gatedElement, children, label)
    if (!isNullable) return groupNode
    return applyNullableToggle(element, groupNode, label, undefined, locale, getLocalizedString(element.help, locale))
  }

  const cleanNode = buildLeafNodeForRepeater(element, formkitType, label, locale, children)
  if (isNullable) {
    cleanNode.if = combineConditions(toggleCondition!, element.if as string | undefined)
    return applyNullableToggle(element, cleanNode as FormKitSchemaNode, label, undefined, locale)
  }

  return cleanNode as FormKitSchemaNode
}

/**
 * Whether a repeater is shown: every nullable group it sits in must be switched on. A repeater is
 * rendered outside its group, so the group's own toggle would otherwise leave it on screen while the
 * group is off, inviting edits that are dropped on save.
 */
export function isRepeaterEnabled(repeater: RepeaterConfig, data: Record<string, unknown>): boolean {
  return repeater.enabledBy.every(path =>
    path.split('.').reduce<unknown>(
      (value, key) => (value && typeof value === 'object' ? (value as Record<string, unknown>)[key] : undefined),
      data,
    ) === true,
  )
}

/**
 * The repeaters inside a group, at the group's data path. A nullable group adds its own "Enable X"
 * toggle to the ones its repeaters must all have switched on; the toggle sits next to the group.
 */
function extractGroupRepeaterConfigs(
  group: FormElement,
  locale: string,
  parentPath: string,
  enabledBy: string[],
): RepeaterConfig[] {
  const name = group.name as string
  const at = (key: string): string => (parentPath ? `${parentPath}.${key}` : key)
  const gates = group.nullable === true ? [...enabledBy, at(nullableToggleName(name))] : enabledBy
  return extractRepeaterConfigs(group.children as FormElement[], locale, at(name), gates)
}

/**
 * Extracts repeater configurations from a form definition.
 */
export function extractRepeaterConfigs(
  formElements: FormElement[],
  locale = 'en',
  parentPath = '',
  enabledBy: string[] = [],
): RepeaterConfig[] {
  if (!formElements || formElements.length === 0) return []

  const repeaters: RepeaterConfig[] = []

  for (const element of formElements) {
    const formkitType = getFormkitType(element)
    const elementName = element.name as string

    // Isolate each element so one malformed repeater (or a group containing one) is skipped
    // rather than throwing out of the computed and breaking every repeater on the form.
    try {
      if (formkitType === 'repeater') {
        const childrenSchema = (element.children as FormElement[] || []).flatMap(
          child => transformElementForRepeater(child, locale),
        ) as FormKitSchemaNode[]

        // Build full path for nested data access
        const fullPath = parentPath ? `${parentPath}.${elementName}` : elementName

        const itemChildren = (element.children as FormElement[]) || []
        repeaters.push({
          name: elementName,
          path: fullPath,
          label: getLocalizedString(element.label, locale),
          help: getLocalizedString(element.help, locale),
          addLabel: getLocalizedString(element.addLabel || element.add_label, locale),
          childrenSchema,
          defaultItem: seedFormDefaults({}, itemChildren),
          min: element.min as number | undefined,
          max: element.max as number | undefined,
          enabledBy,
        })
      }
      else if (formkitType === 'group' && element.children) {
        repeaters.push(...extractGroupRepeaterConfigs(element, locale, parentPath, enabledBy))
      }
    }
    catch (error) {
      console.error(`Error extracting repeater "${elementName ?? '<unknown>'}":`, error)
    }
  }

  return repeaters
}

/**
 * Builds a FormKit schema from form elements.
 */
export function buildFormKitSchema(
  formElements: FormElement[],
  options: TransformOptions = {},
): FormKitSchemaNode[] {
  if (!formElements || formElements.length === 0) return []

  // Isolate each element: a single malformed element is skipped (and logged) instead of
  // collapsing the whole section to []. A blanket try/catch here meant one throwing input
  // took every sibling down with it — e.g. a bad config field wiped the entire Basic Info
  // step (agent_id, name, …), leaving an unusable form.
  return formElements.flatMap((element) => {
    try {
      return transformElementToSchema(element, options)
    }
    catch (error) {
      console.error(`Error transforming form element "${(element?.name as string) ?? '<unknown>'}":`, error)
      return []
    }
  }) as FormKitSchemaNode[]
}

const LOCALE_KEYS = new Set(['de', 'en', 'fr', 'it'])

/**
 * Checks if a value is a LocaleString object (has only locale keys: de, en, fr, it).
 */
function isLocaleStringObject(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return false
  }
  const keys = Object.keys(value as object)
  return keys.length > 0 && keys.every(key => LOCALE_KEYS.has(key))
}

/**
 * Normalizes a LocaleString object:
 * - Always returns an object with all locale fields as strings (empty string for unfilled)
 * - Never returns null - backend expects a dict/LocaleString object, not null
 *
 * Backend validation will determine if empty values are acceptable based on field constraints.
 */
function normalizeLocaleString(localeObj: Record<string, unknown>): Record<string, string> {
  return {
    de: (localeObj.de as string) || '',
    en: (localeObj.en as string) || '',
    fr: (localeObj.fr as string) || '',
    it: (localeObj.it as string) || '',
  }
}

/**
 * Recursively normalizes LocaleString fields in form data before submission.
 * - LocaleString objects → all fields normalized to strings (empty string for unfilled)
 * - Other values are recursively processed
 */
export function normalizeFormLocaleStrings<T>(data: T): T {
  if (data === null || data === undefined) {
    return data
  }

  if (Array.isArray(data)) {
    return data.map(item => normalizeFormLocaleStrings(item)) as T
  }

  if (typeof data === 'object') {
    if (isLocaleStringObject(data)) {
      return normalizeLocaleString(data as Record<string, unknown>) as T
    }

    const result: Record<string, unknown> = {}
    for (const [key, value] of Object.entries(data)) {
      result[key] = normalizeFormLocaleStrings(value)
    }
    return result as T
  }

  return data
}

/**
 * Walks the form schema; for every nullable element whose synthetic toggle is off,
 * replaces the actual field value with `null`. Always strips synthetic toggle keys.
 */
export function coerceNullableToggles(
  data: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  const result: Record<string, unknown> = { ...data }

  for (const element of elements) {
    const name = element.name as string
    if (element.nullable === true) {
      const toggleKey = nullableToggleName(name)
      const enabled = result[toggleKey] === true
      Reflect.deleteProperty(result, toggleKey)
      if (!enabled) {
        result[name] = null
        continue
      }
    }

    const formkitType = getFormkitType(element)
    const children = (element.children as FormElement[] | undefined) ?? []
    const value = result[name]

    if (formkitType === 'group' && value && typeof value === 'object' && !Array.isArray(value)) {
      result[name] = coerceNullableToggles(value as Record<string, unknown>, children)
    }
    else if (formkitType === 'repeater' && Array.isArray(value)) {
      result[name] = value.map(item =>
        item && typeof item === 'object' && !Array.isArray(item)
          ? coerceNullableToggles(item as Record<string, unknown>, children)
          : item,
      )
    }
  }

  for (const key of Object.keys(result)) {
    if (key.startsWith('__') && key.endsWith('__enabled')) {
      Reflect.deleteProperty(result, key)
    }
  }

  return result
}

/**
 * A nullable leaf stored as `null` is seeded with its default too, mirroring how `seedGroupDefault`
 * materialises a null nullable group: `null` means "the toggle is off", not "the input holds nothing",
 * so the field behind the toggle should still offer the default the backend ships (e.g. the memory
 * model starting on the platform-wide one). Safe in both directions — `seedNullableToggles` has
 * already decided the toggle from the raw null-ness, so this cannot switch one on, and
 * `coerceNullableToggles` re-nullifies a disabled field at submit time, so the seeded value is never
 * persisted while the toggle is off.
 */
function isDisabledNullableLeaf(element: FormElement, value: unknown): boolean {
  return element.nullable === true && value === null
}

/**
 * Seed a group field's value: always materialise its children's defaults (starting from
 * the existing object when present, `{}` otherwise — including for a saved `null`). A null
 * nullable group must still hold an object so FormKit can mount and render its children
 * when the user flips the "Enable" toggle on. Visibility is governed by the synthetic
 * toggle (seeded earlier from the raw null-ness by `seedNullableToggles`), and
 * `coerceNullableToggles` re-nullifies disabled subtrees at submit time — so a materialised
 * but disabled group is never persisted.
 */
function seedGroupDefault(value: unknown, children: FormElement[]): Record<string, unknown> {
  const groupValue = value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
  return seedFormDefaults(groupValue, children)
}

/**
 * Seed a repeater field's value: recurse into each existing item, or materialise an
 * empty array for an untouched repeater (done here at load time rather than lazily in
 * the render-time `:model-value` getter, which must stay pure). Any other value is
 * returned unchanged.
 */
function seedRepeaterDefault(value: unknown, children: FormElement[]): unknown {
  if (Array.isArray(value)) {
    return value.map(item =>
      item && typeof item === 'object' && !Array.isArray(item)
        ? seedFormDefaults(item as Record<string, unknown>, children)
        : item,
    )
  }
  return value === undefined ? [] : value
}

/**
 * Recursively fills missing leaf keys with the backend's serialised Pydantic defaults
 * (`element.value`). FormKit no longer receives `value` in the schema (it would clobber
 * the v-model on registration), so defaults must be merged into the form data instead.
 * Existing values — including falsy ones like `false` or `""` — are preserved.
 *
 * NOTE: This helper is load-bearing for edit/clone/template flows but has no direct
 * unit tests yet — Vitest is not configured for packages/web (see packages/web/CLAUDE.md).
 * The Python-side `Form.to_formkit_form()` tests in packages/core lock in what
 * `element.value` looks like; behaviour here is exercised end-to-end on agent and
 * process edit forms.
 */
export function seedFormDefaults(
  data: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  const result: Record<string, unknown> = { ...data }

  for (const element of elements) {
    const name = element.name as string
    const formkitType = getFormkitType(element)
    const children = (element.children as FormElement[] | undefined) ?? []
    const value = result[name]

    if (formkitType === 'group') {
      result[name] = seedGroupDefault(value, children)
    }
    else if (formkitType === 'repeater') {
      result[name] = seedRepeaterDefault(value, children)
    }
    else if (element.value !== undefined && (!(name in result) || isDisabledNullableLeaf(element, value))) {
      result[name] = element.value
    }
  }

  return result
}

/**
 * Recursively seeds synthetic toggle values from initial data. When the field is present in
 * the source data the toggle follows its null-ness (edit/clone). When it is absent — a fresh
 * form — the toggle falls back to the backend's `default_enabled` (the field's data default is
 * non-null), so a nullable field that ships a default (e.g. a prompt, or org_memory) comes up
 * enabled while a `None`-defaulting one (e.g. reranking_config) stays off.
 */
export function seedNullableToggles(
  data: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  const result: Record<string, unknown> = { ...data }

  for (const element of elements) {
    const name = element.name as string
    if (element.nullable === true) {
      result[nullableToggleName(name)] = name in result
        ? result[name] !== null && result[name] !== undefined
        : (element.defaultEnabled ?? element.default_enabled) === true
    }

    const formkitType = getFormkitType(element)
    const children = (element.children as FormElement[] | undefined) ?? []
    const value = result[name]

    if (formkitType === 'group' && value && typeof value === 'object' && !Array.isArray(value)) {
      result[name] = seedNullableToggles(value as Record<string, unknown>, children)
    }
    else if (formkitType === 'repeater' && Array.isArray(value)) {
      result[name] = value.map(item =>
        item && typeof item === 'object' && !Array.isArray(item)
          ? seedNullableToggles(item as Record<string, unknown>, children)
          : item,
      )
    }
  }

  return result
}

/**
 * Keeps only the keys the form declares, at every depth — the walk the API's `reject_undeclared_fields` refuses a
 * submission by. A FormKit form can still hold the values of inputs it no longer renders.
 */
export function pickDeclaredFields(
  data: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  const result: Record<string, unknown> = {}

  for (const element of elements) {
    const name = element.name as string | undefined
    if (!name || !(name in data)) continue

    const formkitType = getFormkitType(element)
    const children = (element.children as FormElement[] | undefined) ?? []
    const value = data[name]

    if (formkitType === 'group' && value && typeof value === 'object' && !Array.isArray(value)) {
      result[name] = pickDeclaredFields(value as Record<string, unknown>, children)
    }
    else if (formkitType === 'repeater' && Array.isArray(value)) {
      result[name] = value.map(item =>
        item && typeof item === 'object' && !Array.isArray(item)
          ? pickDeclaredFields(item as Record<string, unknown>, children)
          : item,
      )
    }
    else {
      result[name] = value
    }
  }

  return result
}

/**
 * Strips FormKit submission artifacts: the `slots` helper key and the repeater validation
 * mirror keys (`__validate__*`) registered by Repeater.vue. Recurses into nested group objects.
 */
export function cleanFormData(data: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(data)) {
    if (key === 'slots' || key.startsWith('__validate__')) continue
    result[key] = value !== null && typeof value === 'object' && !Array.isArray(value)
      ? cleanFormData(value as Record<string, unknown>)
      : value
  }
  return result
}

/**
 * Raw saved/template/empty data → a fully hydrated FormKit model: nullable toggles seeded from
 * the data's null-ness (or `default_enabled` on a fresh form), then groups materialised and
 * leaf defaults filled. Single entry point so create and edit forms hydrate identically.
 */
export function hydrateFormData(
  raw: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  return seedFormDefaults(seedNullableToggles(raw, elements), elements)
}

/**
 * FormKit model → submission payload: disabled nullable subtrees nulled and synthetic toggle
 * keys dropped (coerceNullableToggles), LocaleStrings normalised, FormKit artifacts stripped.
 * Single entry point so create and edit forms serialise identically.
 */
export function serializeFormData(
  data: Record<string, unknown>,
  elements: FormElement[],
): Record<string, unknown> {
  return cleanFormData(normalizeFormLocaleStrings(coerceNullableToggles(data, elements)))
}

/**
 * Categorizes form elements into simple inputs, groups, and repeaters.
 * Used for organizing form elements into stepper steps.
 */
export function categorizeFormElements(formElements: FormElement[]): CategorizedElements {
  if (!formElements || formElements.length === 0) {
    return { simpleElements: [], groupElements: [], repeaterElements: [] }
  }

  const simpleElements: FormElement[] = []
  const groupElements: FormElement[] = []
  const repeaterElements: FormElement[] = []

  for (const element of formElements) {
    const formkitType = getFormkitType(element)

    if (formkitType === 'group') {
      groupElements.push(element)
    }
    else if (formkitType === 'repeater') {
      repeaterElements.push(element)
    }
    else {
      simpleElements.push(element)
    }
  }

  return { simpleElements, groupElements, repeaterElements }
}

/**
 * Extracts group configurations from form elements.
 * Similar to extractRepeaterConfigs but for group elements.
 */
export function extractGroupConfigs(
  formElements: FormElement[],
  locale = 'en',
): GroupConfig[] {
  if (!formElements || formElements.length === 0) return []

  const groups: GroupConfig[] = []

  for (const element of formElements) {
    if (getFormkitType(element) !== 'group') continue

    // Isolate each group so a single malformed group is skipped rather than throwing out
    // of the computed and blanking the whole step list.
    try {
      const schema = transformElementToSchema(element, { locale })
      const schemaArray = Array.isArray(schema) ? schema : [schema]
      if (schemaArray.length === 0) continue

      groups.push({
        name: element.name as string,
        label: getLocalizedString(element.label, locale),
        schema: schemaArray,
      })
    }
    catch (error) {
      console.error(`Error transforming group "${(element?.name as string) ?? '<unknown>'}":`, error)
    }
  }

  return groups
}
