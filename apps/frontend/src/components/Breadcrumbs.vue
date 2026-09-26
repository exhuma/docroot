<!--
  Route-driven breadcrumb trail for the namespace/project/version
  browsing hierarchy. Reads segments straight from the current route
  so pages never need to pass params down or keep parallel nav state.

  Renders nothing on the namespace list itself (there is nothing to
  navigate "up" to), and nothing on standalone pages (disk usage, the
  manual, OIDC callbacks) that aren't part of this hierarchy.
-->
<template>
  <v-breadcrumbs v-if="items.length > 1" density="compact" :items="items" />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

interface Crumb {
  title: string
  to?: string
  disabled?: boolean
}

const { t } = useI18n()
const route = useRoute()

/**
 * Breadcrumb trail derived from the current route's params.
 *
 * Always starts at the namespace list. Adds one crumb per level
 * actually present on the route (namespace, then project, then
 * version — the docs viewer only). The final crumb represents the
 * current page, so it's marked `disabled` and given no `to`.
 */
const items = computed<Crumb[]>(() => {
  const { namespace, project, version } = route.params as {
    namespace?: string
    project?: string
    version?: string
  }

  const links: { title: string; to: string }[] = [{ title: t('namespaces'), to: '/' }]
  if (namespace) {
    links.push({ title: namespace, to: `/${namespace}` })
  }
  if (project) {
    links.push({ title: project, to: `/${namespace}/${project}` })
  }
  if (version) {
    links.push({ title: version, to: '' })
  }

  return links.map((link, index) =>
    index === links.length - 1 ? { title: link.title, disabled: true } : link,
  )
})
</script>
