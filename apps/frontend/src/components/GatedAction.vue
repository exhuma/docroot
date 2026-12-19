<template>
  <!--
    An action the caller may not take is shown disabled, with the
    reason in a tooltip.  A disabled button gets no pointer or focus
    events, so the wrapper carries the tooltip and takes the focus.
  -->
  <v-tooltip :disabled="allowed" location="bottom" :text="reason">
    <template #activator="{ props: tip }">
      <span
        v-bind="tip"
        :aria-label="allowed ? undefined : reason"
        class="d-inline-block"
        :tabindex="allowed ? undefined : 0"
        @click="onClick"
      >
        <slot :disabled="!allowed" />
      </span>
    </template>
  </v-tooltip>
</template>

<script setup lang="ts">
const props = defineProps<{
  /** True when the caller may take the action. */
  allowed: boolean
  /** Why the action is unavailable and how to get it. */
  reason: string
}>()

/** Keep a click on the disabled action from reaching a link around it. */
function onClick(event: MouseEvent) {
  if (!props.allowed) event.preventDefault()
}
</script>
