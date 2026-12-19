<template>
  <v-dialog max-width="500" :model-value="modelValue">
    <v-form @submit.prevent="onSubmit">
      <v-card :title="t('uploadTitle')">
        <v-card-text>
          <v-file-input v-model="file" accept=".zip" :label="t('upload')" variant="outlined" />
          <v-text-field
            v-model="versionName"
            class="mt-2"
            :hint="t('versionOptionalHint')"
            :label="t('version')"
            persistent-hint
            variant="outlined"
          />
          <v-text-field
            v-if="!versionName"
            v-model="buildKey"
            class="mt-2"
            :hint="t('buildKeyHint')"
            :label="t('buildKeyLabel')"
            persistent-hint
            variant="outlined"
          />
          <v-text-field
            v-model="localeName"
            class="mt-2"
            hint="2-letter code, e.g. en"
            :label="t('locale')"
            variant="outlined"
          />
          <v-text-field
            v-model="refName"
            class="mt-2"
            clearable
            hint="Leave blank to upload without assigning a ref"
            :label="t('refLabel')"
            variant="outlined"
          />
          <v-alert v-if="errorMsg" class="mt-2" type="error">
            {{ errorMsg }}
          </v-alert>
          <v-alert v-if="successMsg" class="mt-2" type="success">
            {{ successMsg }}
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn @click="emit('update:modelValue', false)">
            {{ t('cancel') }}
          </v-btn>
          <v-btn
            color="primary"
            :disabled="!canSubmit"
            :loading="loading"
            type="submit"
          >
            {{ t('upload') }}
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-form>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { api } from '@/api'
import { guessFromFilename } from '@/filename'

const props = defineProps<{
  modelValue?: boolean
  namespace: string
  project: string
  token: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'uploaded'): void
}>()

const { t } = useI18n()

const file = ref<File | null>(null)
const versionName = ref('')
const buildKey = ref('')
const localeName = ref('en')
const refName = ref('latest')
const loading = ref(false)
const errorMsg = ref<string | null>(null)
const successMsg = ref<string | null>(null)
/** The project's versioning scheme, else the namespace's; '' if none. */
const versioning = ref('')

onMounted(async () => {
  try {
    const [projects, namespaces] = await Promise.all([
      api.listProjects(props.namespace, props.token),
      api.listNamespaces(props.token),
    ])
    versioning.value =
      projects.find((p) => p.name === props.project)?.versioning ||
      namespaces.find((n) => n.name === props.namespace)?.versioning ||
      ''
  } catch {
    // ponytail: without the scheme only the locale is guessed.
  }
})

/** Pre-fill version and locale from the file name; keep what is not found. */
watch(file, (f) => {
  if (!f) return
  const guess = guessFromFilename(f.name, versioning.value)
  if (guess.version) versionName.value = guess.version
  if (guess.locale) localeName.value = guess.locale
})

/** A version, or a build key with a ref; plus a file and a locale. */
const canSubmit = computed(
  () =>
    !!file.value &&
    !!localeName.value &&
    (!!versionName.value || (!!buildKey.value && !!refName.value)),
)

async function onSubmit() {
  const f = file.value
  if (!f || !canSubmit.value) return
  loading.value = true
  errorMsg.value = null
  successMsg.value = null
  try {
    const form = new FormData()
    form.append('file', f)
    if (versionName.value) {
      form.append('version', versionName.value)
    } else {
      form.append('build', buildKey.value)
    }
    form.append('locale', localeName.value)
    if (refName.value) {
      form.append('ref', refName.value)
    }
    await api.uploadVersion(props.namespace, props.project, form, props.token)
    successMsg.value = t('uploadSuccess')
    emit('uploaded')
  } catch (error) {
    errorMsg.value = t('uploadError') + ': ' + (error as Error).message
  } finally {
    loading.value = false
  }
}
</script>
