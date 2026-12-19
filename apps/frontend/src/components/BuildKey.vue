<template>
  <v-tooltip location="top" :text="copied ? t('copied') : buildKey">
    <template #activator="{ props: tip }">
      <button
        v-bind="tip"
        :aria-label="t('copyBuildKey')"
        class="build-key text-medium-emphasis"
        type="button"
        @click="copy"
      >
        <code>{{ shown }}</code>
      </button>
    </template>
  </v-tooltip>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** Build key chosen by the uploader, e.g. a commit SHA. */
  buildKey: string
}>()

const { t } = useI18n()
const copied = ref(false)

/** Long keys (commit SHAs) are cut to 8 characters; short ones stay. */
const shown = computed(() =>
  props.buildKey.length > 12 ? props.buildKey.slice(0, 8) : props.buildKey,
)

/**
 * Copy the full key, never the shortened one, and confirm it.
 *
 * Without a clipboard (plain HTTP), the tooltip still shows the full
 * key to select by hand.
 */
async function copy() {
  try {
    await navigator.clipboard.writeText(props.buildKey)
  } catch {
    return
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1500)
}
</script>

<style scoped>
.build-key {
  cursor: copy;
}
</style>
