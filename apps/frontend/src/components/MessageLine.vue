<template>
  <!--
    Reserved message line, e.g. above a dialog's buttons: two lines high
    also while empty, so the buttons never move.  Longer text is cut;
    the tooltip shows all of it.
  -->
  <div class="dialog-message" :class="`text-${type}`" role="status" :title="text ?? undefined">
    {{ text }}
  </div>
</template>

<script setup lang="ts">
defineProps<{
  /** Message to show, or null to keep the line empty. */
  text: string | null
  /** Theme colour of the message: an error, or a success or info note. */
  type: 'error' | 'success' | 'info'
}>()
</script>

<style scoped>
.dialog-message {
  height: 3em;
  line-height: 1.5em;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
</style>
