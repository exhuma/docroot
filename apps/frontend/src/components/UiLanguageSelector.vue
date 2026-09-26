<!--
  Reusable selector for the application's UI display language
  (vue-i18n's `locale`) — not to be confused with a documentation
  content locale (see DocsPage.vue), which is a separate concept.

  Callers should pass `useI18n().availableLocales` as `languages` so
  the option list always matches the registered translation catalogs
  instead of a separately maintained, easily stale list.
-->
<template>
  <v-select
    density="compact"
    hide-details
    :items="languages"
    :label="t('language')"
    :model-value="modelValue"
    style="max-width: 120px"
    variant="outlined"
    @update:model-value="$emit('update:modelValue', $event)"
  />
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

defineProps<{
  /** Currently selected language code (e.g. `en`). Bind via `v-model`. */
  modelValue: string
  /** Language codes to offer, e.g. `useI18n().availableLocales`. */
  languages: string[]
}>()

defineEmits<{
  (e: 'update:modelValue', value: string): void
}>()
</script>
