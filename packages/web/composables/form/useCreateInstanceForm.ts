import {
  type FormElement,
  type GroupConfig,
  type RepeaterConfig,
  buildFormKitSchema,
  categorizeFormElements,
  extractGroupConfigs,
  extractRepeaterConfigs,
  isRepeaterEnabled,
  getNestedValue,
  hydrateFormData,
  setNestedValue,
} from './useFormKitTransform'

import type { FormKitSchemaNode } from '@formkit/core'
import type { Ref } from 'vue'

/**
 * One step after the basic fields: a section, or a list drawn outside its section. `value` is the step's number in
 * the stepper, counted from the basic fields' step.
 */
export type CreateFormStep
  = | { kind: 'group', key: string, value: number, group: GroupConfig }
    | { kind: 'repeater', key: string, value: number, repeater: RepeaterConfig }

export interface ClassDataLike {
  form: unknown[]
  templates?: Array<Record<string, unknown>>
}

export interface CreateInstanceFormOptions<T extends ClassDataLike> {
  /** Reactive list of available class definitions (agent classes, process classes, etc.) */
  classes: Ref<T[] | undefined>
  /** Property name used to identify a class (e.g. 'agent_class', 'process_class') */
  classField: string
  /** Property name used as fallback label in templates (e.g. 'agent_id', 'process_id') */
  idField: string
  /** Getter for the initial class selection (from component props) */
  initialClass: () => string
  /** Current locale ref for i18n-aware form rendering */
  locale: Ref<string>
}

/**
 * Shared form logic for creating agent/process instances from class definitions.
 *
 * Handles class selection, FormKit schema generation, stepper navigation, and form data
 * lifecycle. Hydration is shared with the edit form via `hydrateFormData` (and submission via
 * `serializeFormData`) so create and edit behave identically. Template/clone pre-filling is
 * done via applyInitialData(); domain-specific submission stays in the calling component.
 */
export function useCreateInstanceForm<T extends ClassDataLike>(options: CreateInstanceFormOptions<T>) {
  const { classes, classField, initialClass, locale } = options

  const selectedClass = ref<string>(initialClass())
  const formData = ref<Record<string, unknown>>({})
  const activeStep = ref(0)

  watch(initialClass, (newClass) => {
    if (newClass) {
      selectedClass.value = newClass
    }
  })

  const selectedClassData = computed<T | undefined>(() => {
    if (!selectedClass.value || !classes.value) return undefined
    return classes.value.find(c => c[classField as keyof T] === selectedClass.value)
  })

  const configForm = computed(() => selectedClassData.value?.form ?? [])

  const categorizedElements = computed(() => {
    return categorizeFormElements(configForm.value as FormElement[])
  })

  const simpleElementsSchema = computed<FormKitSchemaNode[]>(() => {
    return buildFormKitSchema(categorizedElements.value.simpleElements, { locale: locale.value })
  })

  const groupConfigs = computed<GroupConfig[]>(() => {
    return extractGroupConfigs(configForm.value as FormElement[], locale.value)
  })

  const repeaterConfigs = computed<RepeaterConfig[]>(() => {
    return extractRepeaterConfigs(configForm.value as FormElement[], locale.value)
      .filter(repeater => isRepeaterEnabled(repeater, formData.value))
  })

  const hasSimpleElements = computed(() => simpleElementsSchema.value.length > 0)

  /**
   * Sections and lists in the order the form declares them, each list right after the section holding it: a list is
   * drawn outside its section, and a later section may depend on it, as a profile's document type on its collections.
   */
  const steps = computed<CreateFormStep[]>(() => {
    const topLevelNames = (configForm.value as FormElement[]).map(element => element.name as string)
    const positionOf = (path: string) => {
      const index = topLevelNames.indexOf(path.split('.')[0] ?? path)
      return index === -1 ? topLevelNames.length : index
    }
    const ranked = [
      ...groupConfigs.value.map((group, order) => ({ position: positionOf(group.name), afterSection: 0, order, step: { kind: 'group' as const, key: `group-${group.name}`, group } })),
      ...repeaterConfigs.value.map((repeater, order) => ({ position: positionOf(repeater.path), afterSection: 1, order, step: { kind: 'repeater' as const, key: `repeater-${repeater.path}`, repeater } })),
    ].sort((first, second) => first.position - second.position || first.afterSection - second.afterSection || first.order - second.order)
    const firstValue = hasSimpleElements.value ? 1 : 0
    return ranked.map(({ step }, index) => ({ ...step, value: firstValue + index }))
  })

  function getRepeaterData(path: string): Record<string, unknown>[] {
    return getNestedValue(formData.value, path)
  }

  function setRepeaterData(path: string, value: Record<string, unknown>[]): void {
    setNestedValue(formData.value, path, value)
  }

  // Reseed only when the chosen class changes; a refetch hands back a new reference for the
  // same class, and reseeding on that churn would wipe the user's input (issue #38).
  let seededForClass: string | null = null
  watch([selectedClass, selectedClassData], () => {
    if (seededForClass === selectedClass.value) return
    if (!selectedClassData.value) return
    formData.value = selectedClassData.value.form && selectedClassData.value.form.length > 0
      ? hydrateFormData({}, configForm.value as FormElement[])
      : {}
    seededForClass = selectedClass.value
  }, { immediate: true })

  function applyInitialData(data: Record<string, unknown>) {
    // Hydrate from the template/clone data: nullable toggles follow the data's null-ness,
    // missing leaves fall back to their backend defaults — identical to the edit form.
    formData.value = hydrateFormData(data, configForm.value as FormElement[])
    seededForClass = selectedClass.value
  }

  function resetForm() {
    selectedClass.value = initialClass()
    formData.value = hydrateFormData({}, configForm.value as FormElement[])
    activeStep.value = 0
    seededForClass = selectedClassData.value ? selectedClass.value : null
  }

  return {
    selectedClass,
    formData,
    activeStep,
    selectedClassData,
    configForm,
    categorizedElements,
    simpleElementsSchema,
    groupConfigs,
    repeaterConfigs,
    hasSimpleElements,
    steps,
    getRepeaterData,
    setRepeaterData,
    applyInitialData,
    resetForm,
  }
}
