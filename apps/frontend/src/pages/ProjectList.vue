<template>
  <v-app-bar>
    <v-img class="ml-2 mr-1" height="36" max-width="110" src="@/assets/logo.svg" />
    <v-btn icon="mdi-arrow-left" :to="`/`" />
    <v-toolbar-title> {{ namespace }} — {{ t('projects') }} </v-toolbar-title>
    <v-spacer />
    <AuthBar />
    <v-progress-linear v-if="loading" absolute color="primary" indeterminate location="bottom" />
  </v-app-bar>

  <v-container>
    <v-list v-if="projects.length > 0">
      <v-list-item
        v-for="proj in projects"
        :key="proj.name"
        link
        :title="proj.display_name || proj.name"
        :to="`/${namespace}/${proj.name}`"
      />
    </v-list>

    <v-empty-state v-else-if="!loading" :title="t('noProjects')" />

    <GatedAction v-slot="{ disabled }" :allowed="permissions.write" class="mt-4" :reason="t('needsWrite')">
      <v-btn color="primary" :disabled="disabled" prepend-icon="mdi-plus" @click="createDialog = true">
        {{ t('create') }}
      </v-btn>
    </GatedAction>
  </v-container>

  <v-dialog v-model="createDialog" max-width="500">
    <v-form @submit.prevent="onCreate">
      <v-card :title="t('projects')">
        <v-card-text>
          <v-text-field v-model="newName" autofocus :label="t('name')" variant="outlined" />
          <v-select
            v-model="newVersioningScheme"
            class="mt-2"
            :items="versioningOptions"
            :label="t('versioningScheme')"
            variant="outlined"
          />
          <v-text-field
            v-if="newVersioningScheme === '__custom__'"
            v-model="newVersioningCustom"
            class="mt-2"
            :hint="t('versioningCustomHint')"
            :label="t('versioningCustomLabel')"
            persistent-hint
            variant="outlined"
          />
          <MessageLine :text="createError" type="error" />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn @click="onCancelCreate">
            {{ t('back') }}
          </v-btn>
          <v-btn color="primary" :disabled="!newName" type="submit">
            {{ t('create') }}
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-form>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { api, NO_PERMISSIONS, type Permissions, type Project } from '@/api'
import { token } from '@/auth'
import AuthBar from '@/components/AuthBar.vue'
import GatedAction from '@/components/GatedAction.vue'
import MessageLine from '@/components/MessageLine.vue'
import { useStatus } from '@/status'

const { t } = useI18n()
const route = useRoute()
const namespace = route.params.namespace as string

const projects = ref<Project[]>([])
const permissions = ref<Permissions>(NO_PERMISSIONS)
const loading = ref(false)
const status = useStatus()
const createDialog = ref(false)
/** Why the last create failed, shown in the dialog next to the input. */
const createError = ref<string | null>(null)
const newName = ref('')
const newVersioningScheme = ref('')
const newVersioningCustom = ref('')

const versioningOptions = computed(() => [
  { title: t('versioningNone'), value: '' },
  { title: t('versioningSemver'), value: 'semver' },
  { title: t('versioningCalver'), value: 'calver' },
  { title: t('versioningPep440'), value: 'pep440' },
  { title: t('versioningCustom'), value: '__custom__' },
])

async function load() {
  loading.value = true
  status.clear()
  try {
    ;[projects.value, permissions.value] = await Promise.all([
      api.listProjects(namespace, token.value),
      api.getPermissions(namespace, token.value),
    ])
  } catch (error_) {
    status.showError((error_ as Error).message)
  } finally {
    loading.value = false
  }
}

function onCancelCreate() {
  createDialog.value = false
  createError.value = null
  newName.value = ''
  newVersioningScheme.value = ''
  newVersioningCustom.value = ''
}

async function onCreate() {
  if (!newName.value || !token.value) return
  const versioning =
    newVersioningScheme.value === '__custom__'
      ? newVersioningCustom.value
      : newVersioningScheme.value
  createError.value = null
  try {
    await api.createProject(namespace, newName.value, token.value, versioning)
    createDialog.value = false
    newName.value = ''
    newVersioningScheme.value = ''
    newVersioningCustom.value = ''
    await load()
  } catch (error_) {
    createError.value = (error_ as Error).message
  }
}

onMounted(load)
// Logging in or out changes what the caller may do here.
watch(token, load)
</script>
