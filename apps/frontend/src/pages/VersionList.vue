<template>
  <v-app-bar>
    <v-img class="ml-2 mr-1" height="36" max-width="110" src="@/assets/logo.svg" />
    <v-btn icon="mdi-arrow-left" :to="`/${namespace}`" />
    <v-toolbar-title> {{ namespace }}/{{ project }} — {{ t('versions') }} </v-toolbar-title>
    <v-spacer />
    <GatedAction v-slot="{ disabled }" :allowed="permissions.write" :reason="t('needsWrite')">
      <v-btn :disabled="disabled" prepend-icon="mdi-upload" @click="uploadDialog = true">
        {{ t('upload') }}
      </v-btn>
    </GatedAction>
    <AuthBar />
    <v-progress-linear v-if="loading" absolute color="primary" indeterminate location="bottom" />
  </v-app-bar>

  <v-container>
    <v-data-table
      :headers="headers"
      hover
      item-value="name"
      :items="versions"
      :items-per-page="-1"
      :no-data-text="t('noVersions')"
    >
      <template #item.name="{ item }">
        <span v-if="item.build" class="text-medium-emphasis text-no-wrap">
          {{ t('build') }} <BuildKey :build-key="item.name.slice(1)" />
        </span>
        <template v-else>{{ item.name }}</template>
        <v-chip
          v-for="ref in item.refs"
          :key="ref"
          class="ml-2"
          :color="ref === 'latest' ? 'green' : 'teal'"
          label
          size="small"
        >
          {{ ref }}
        </v-chip>
      </template>

      <template #item.built_at="{ item }">
        <span class="text-no-wrap">{{ item.built_at ? formatDateTime(item.built_at) : '' }}</span>
      </template>

      <template #item.locales="{ item }">
        <v-chip
          v-for="loc in item.locales"
          :key="loc"
          class="mr-1"
          label
          size="small"
          :to="`/${namespace}/${project}/docs/${docsName(item)}/${loc}`"
        >
          {{ loc }}
        </v-chip>
      </template>

      <template #item.actions="{ item }">
        <div class="d-flex justify-end">
          <GatedAction v-slot="{ disabled }" :allowed="permissions.write" :reason="t('needsWrite')">
            <v-btn
              :aria-label="t('manageRefs')"
              density="compact"
              :disabled="disabled"
              icon="mdi-tag-multiple"
              size="small"
              :title="t('manageRefs')"
              @click="openRefDialog(item)"
            />
          </GatedAction>
        </div>
      </template>

      <template #bottom />
    </v-data-table>
  </v-container>

  <UploadDialog
    v-if="uploadDialog && token"
    v-model="uploadDialog"
    :namespace="namespace"
    :project="project"
    :token="token"
    @uploaded="onUploaded"
  />

  <RefManageDialog
    v-if="refDialog && token"
    v-model="refDialog"
    :label="refDialogLabel"
    :namespace="namespace"
    :project="project"
    :token="token"
    :version="refDialogVersion"
    @updated="load"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { api, NO_PERMISSIONS, type Permissions, type VersionInfo } from '@/api'
import { token } from '@/auth'
import AuthBar from '@/components/AuthBar.vue'
import BuildKey from '@/components/BuildKey.vue'
import GatedAction from '@/components/GatedAction.vue'
import RefManageDialog from '@/components/RefManageDialog.vue'
import UploadDialog from '@/components/UploadDialog.vue'
import { formatDateTime } from '@/format'
import { useStatus } from '@/status'

const { t } = useI18n()
const route = useRoute()
const namespace = route.params.namespace as string
const project = route.params.project as string

const versions = ref<VersionInfo[]>([])
const permissions = ref<Permissions>(NO_PERMISSIONS)
const loading = ref(false)
const status = useStatus()
const uploadDialog = ref(false)
const refDialog = ref(false)
const refDialogVersion = ref('')
const refDialogLabel = ref<string | undefined>()

const headers = computed(() => [
  { title: t('version'), key: 'name', sortable: false },
  { title: t('builtAt'), key: 'built_at', sortable: false },
  { title: t('locales'), key: 'locales', sortable: false },
  { title: t('actions'), key: 'actions', sortable: false, width: '48px' },
])

async function load() {
  loading.value = true
  status.clear()
  try {
    ;[versions.value, permissions.value] = await Promise.all([
      api.listVersions(namespace, project, token.value),
      api.getPermissions(namespace, token.value),
    ])
  } catch (error_) {
    status.showError((error_ as Error).message)
  } finally {
    loading.value = false
  }
}

async function onUploaded() {
  uploadDialog.value = false
  await load()
}

function openRefDialog(item: VersionInfo) {
  refDialogVersion.value = item.name
  refDialogLabel.value = item.build ? buildLabel(item) : undefined
  refDialog.value = true
}

/** Label for a build in the ref dialog: its key, the name without `@`. */
function buildLabel(item: VersionInfo): string {
  return t('buildLabel', { key: item.name.slice(1) })
}

/** Name used in docs links: a build is reached through its first ref. */
function docsName(item: VersionInfo): string {
  return item.build ? (item.refs[0] ?? item.name) : item.name
}

onMounted(load)
// Logging in or out changes what the caller may do here.
watch(token, load)
</script>
