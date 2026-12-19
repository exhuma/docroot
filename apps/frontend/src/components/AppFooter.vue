<template>
  <v-footer app class="app-footer" height="36">
    <!--
      Status line: always rendered with a fixed height, so a message
      appearing or going never moves anything.  Long text is cut; a
      click shows all of it.
    -->
    <div class="app-footer__status" role="status">
      <v-menu v-if="message" location="top">
        <template #activator="{ props: menu }">
          <button v-bind="menu" class="text-error text-truncate" type="button">
            <v-icon size="small">mdi-alert-circle</v-icon>
            {{ message }}
          </button>
        </template>
        <v-card max-width="600">
          <v-card-text class="text-error">{{ message }}</v-card-text>
          <v-card-actions>
            <v-spacer />
            <v-btn @click="clear">{{ t('dismiss') }}</v-btn>
          </v-card-actions>
        </v-card>
      </v-menu>
    </div>
    <BuildMeta class="app-footer__meta" />
  </v-footer>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import BuildMeta from '@/components/BuildMeta.vue'
import { useStatus } from '@/status'

const { t } = useI18n()
const { message, clear } = useStatus()
</script>

<style scoped>
.app-footer {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 16px;
}

.app-footer__status {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
}

.app-footer__status button {
  max-width: 100%;
  text-align: left;
}

.app-footer__meta {
  flex-shrink: 0;
  opacity: 0.4;
  transition: opacity 0.2s ease;
}

.app-footer__meta:hover {
  opacity: 1;
}
</style>
