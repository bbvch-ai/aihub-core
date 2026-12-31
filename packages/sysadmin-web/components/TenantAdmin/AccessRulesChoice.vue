<template>
  <div
    class="col-span-2 grid grid-cols-2 lg:grid-cols-subgrid"
    role="radiogroup"
    :aria-label="t('tenant_admin.access_rules_transfer.action_for', { name: subject })"
  >
    <label
      v-for="option in options"
      :key="option.label"
      :for="`${name}-${option.label}`"
      class="flex min-h-10 cursor-pointer items-center gap-2 text-sm font-medium lg:whitespace-nowrap"
    >
      <RadioButton
        v-model="picked"
        :input-id="`${name}-${option.label}`"
        :name="name"
        :value="option.value"
      />
      {{ t(`tenant_admin.access_rules_transfer.actions.${option.label}`) }}
    </label>
  </div>
</template>

<script setup lang="ts">
const props = defineProps<{ action: 'add' | 'add_all' | 'remove', subject: string }>()
const picked = defineModel<boolean | null>({ required: true })

const { t } = useI18n()
const name = useId()
const options = computed(() => [{ value: true, label: props.action }, { value: false, label: props.action === 'add_all' ? 'skip_all' : 'skip' }])
</script>
