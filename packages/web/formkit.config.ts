import AgentSelector from '@core/components/FormKit/AgentSelector.vue'
import BoundedInputNumber from '@core/components/FormKit/BoundedInputNumber.vue'
import ChipsInput from '@core/components/FormKit/ChipsInput.vue'
import ColumnSelect from '@core/components/FormKit/ColumnSelect.vue'
import DocumentTypeSelect from '@core/components/FormKit/DocumentTypeSelect.vue'
import IconSelector from '@core/components/FormKit/IconSelector.vue'
import KnowledgeCollectionSelector from '@core/components/FormKit/KnowledgeCollectionSelector.vue'
import KnowledgeDatabaseSelector from '@core/components/FormKit/KnowledgeDatabaseSelector.vue'
import LocaleInput from '@core/components/FormKit/LocaleInput.vue'
import ModelBoundNumber from '@core/components/FormKit/ModelBoundNumber.vue'
import ModelGatedCheckbox from '@core/components/FormKit/ModelGatedCheckbox.vue'
import ModelSelect from '@core/components/FormKit/ModelSelect.vue'
import SecretFileInput from '@core/components/FormKit/SecretFileInput.vue'
import TenantSelect from '@core/components/FormKit/TenantSelect.vue'
import VectorStoreInput from '@core/components/FormKit/VectorStoreInput.vue'
import { en, de, fr, it } from '@formkit/i18n'
import { createInput } from '@formkit/vue'
import { primeInputs } from '@sfxcode/formkit-primevue'

import type { FormKitNode } from '@formkit/core'
import type { DefaultConfigOptions, PluginConfigs } from '@formkit/vue'

const LOCALES = ['de', 'en', 'fr', 'it'] as const

// FormKit's built-in `required` rule only asks whether a value is present, and a localeInput's
// value is always a `{de, en, fr, it}` object — non-empty, so `required` passes even when every
// locale inside it is blank. Backend `LocaleInput` elements emit `localeRequired` instead
// (see packages/core/swiss_ai_hub/core/form/elements/locale_input.py).
function localeRequired(node: FormKitNode): boolean {
  const value = node.value as Record<string, string | null> | null | undefined
  if (!value) return false
  return LOCALES.some(locale => !!value[locale]?.trim())
}

// FormKit skips a rule entirely when the node's value is empty, unless the rule opts out —
// which is why the built-in `required` sets this too. Without it the rule would never run on a
// never-touched field, whose value is still `null`, and a blank Name would pass on a fresh
// create form: precisely the case this rule exists to catch.
localeRequired.skipEmpty = false

// FormKit's built-in `length` rule measures the `{de, en, fr, it}` object, not the text inside it.
// Backend `LocaleInput` elements with a `max_length` emit this rule; the API enforces the same
// limit on save (see packages/core/swiss_ai_hub/core/form/elements/locale_input.py).
function localeMaxLength(node: FormKitNode, max: string): boolean {
  const value = node.value as Record<string, string | null> | null | undefined
  return Object.values(value ?? {}).every(text => !text || [...text.trim()].length <= Number(max))
}

// Same shape of problem for agentSelector: its value is always an `{agent_class, agent_id}` object,
// so picking a class alone yields a non-empty object with a blank `agent_id` that `required` accepts.
// A blank id then renders as a NATS wildcard at runtime and the delegation reaches no agent at all.
// Backend `AgentSelector` elements emit `agentRefRequired` instead
// (see packages/core/swiss_ai_hub/core/form/elements/agent_selector.py).
function agentRefRequired(node: FormKitNode): boolean {
  const value = node.value as { agent_class?: string | null, agent_id?: string | null } | null | undefined
  if (!value) return false
  return !!value.agent_class?.trim() && !!value.agent_id?.trim()
}

// As with localeRequired: without this the rule never runs on a never-touched field, whose value is
// still `null`, so a fresh create form would submit with no agent selected at all.
agentRefRequired.skipEmpty = false

/**
 * Passes when the value is listed in the sibling field named by `address`, or when that list is
 * empty — backend allow-lists treat empty as unrestricted. Reading the sibling through `node.at()`
 * registers it as a validation dependency, so FormKit re-runs this rule when the list itself
 * changes, not only when this field does.
 *
 * Advisory only: it exists so an admin sees the conflict in the form. The backend never depends on
 * it — a value outside the allow-list is rejected where it is actually used.
 */
const memberOf: PluginConfigs['rules'][string] = (node, address: string) => {
  const allowed = node.at(address)?.value
  if (!Array.isArray(allowed) || allowed.length === 0) return true
  return allowed.includes(node.value)
}

const localeRequiredMessages = {
  de: 'Mindestens eine Sprache muss ausgefüllt sein.',
  en: 'At least one language must be filled in.',
  fr: 'Au moins une langue doit être renseignée.',
  it: 'Almeno una lingua deve essere compilata.',
}

const localeMaxLengthMessages: Record<typeof LOCALES[number], (max: string) => string> = {
  de: max => `Maximal ${max} Zeichen pro Sprache.`,
  en: max => `At most ${max} characters per language.`,
  fr: max => `Au maximum ${max} caractères par langue.`,
  it: max => `Al massimo ${max} caratteri per lingua.`,
}

const agentRefRequiredMessages = {
  de: 'Bitte wählen Sie einen Agententyp und ein Agentenprofil aus.',
  en: 'Please select both an agent type and an agent profile.',
  fr: 'Veuillez sélectionner un type d\'agent et un profil d\'agent.',
  it: 'Seleziona sia un tipo di agente sia un profilo di agente.',
}

const memberOfMessages = {
  de: 'Dieser Wert steht nicht in der Liste der erlaubten Werte.',
  en: 'This value is not in the allowed list.',
  fr: 'Cette valeur ne figure pas dans la liste des valeurs autorisées.',
  it: 'Questo valore non è presente nell\'elenco dei valori consentiti.',
}

const config: DefaultConfigOptions = {
  rules: { localeRequired, localeMaxLength, agentRefRequired, memberOf },
  messages: Object.fromEntries(
    LOCALES.map(locale => [locale, {
      validation: {
        localeRequired: localeRequiredMessages[locale],
        localeMaxLength: ({ args }: { args: string[] }) => localeMaxLengthMessages[locale](args[0]!),
        agentRefRequired: agentRefRequiredMessages[locale],
        memberOf: memberOfMessages[locale],
      },
    }]),
  ),
  inputs: {
    ...primeInputs,
    // Replaces the library's own: PrimeVue applies `max` only on blur, and typing past it showed numbers no save accepts.
    primeInputNumber: createInput(BoundedInputNumber, {
      props: primeInputs.primeInputNumber.props,
      family: 'PrimeInput',
    }),
    agentSelector: createInput(AgentSelector, {
      props: ['startEvent', 'agentClass', 'classPlaceholder', 'idPlaceholder', 'filter'],
    }),
    chipsInput: createInput(ChipsInput, {
      props: ['placeholder'],
    }),
    knowledgeCollectionSelector: createInput(KnowledgeCollectionSelector, {
      props: ['agentRef', 'placeholder', 'filter'],
    }),
    documentTypeSelect: createInput(DocumentTypeSelect, {
      props: ['collectionsRef', 'options', 'placeholder'],
    }),
    columnSelect: createInput(ColumnSelect, {
      props: ['typeRef', 'columnsByType', 'placeholder'],
    }),
    knowledgeDatabaseSelector: createInput(KnowledgeDatabaseSelector, {
      props: ['placeholder', 'filter'],
    }),
    iconSelector: createInput(IconSelector, {
      props: ['options', 'placeholder'],
    }),
    localeInput: createInput(LocaleInput, {
      props: ['inputType', 'rows', 'placeholder', 'allowTranslation', 'maxLength'],
    }),
    modelBoundNumber: createInput(ModelBoundNumber, {
      props: ['modelRef', 'maxFrom', 'defaultFrom', 'fallbackDefault', 'overrideLabel', 'fillFactor', 'min', 'max', 'step', 'minFractionDigits', 'maxFractionDigits', 'useGrouping'],
    }),
    modelGatedCheckbox: createInput(ModelGatedCheckbox, {
      props: ['modelRef', 'requires'],
    }),
    modelSelect: createInput(ModelSelect, {
      props: ['mode', 'placeholder', 'filter', 'showClear', 'requirements'],
    }),
    secretFileInput: createInput(SecretFileInput, {
      props: ['accept', 'maxSizeBytes', 'placeholder'],
    }),
    tenantSelect: createInput(TenantSelect, {
      props: ['placeholder', 'filter'],
    }),
    vectorStoreInput: createInput(VectorStoreInput, {
      props: ['databasePlaceholder', 'namespacePlaceholder', 'filter'],
    }),
  },
  locales: { en, de, fr, it },
  locale: 'en',
}

export default config
