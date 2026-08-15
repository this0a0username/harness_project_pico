<script setup>
defineProps({
  run: {
    type: Object,
    default: null,
  },
  expanded: {
    type: Boolean,
    default: false,
  },
  detailsDisabled: {
    type: Boolean,
    default: false,
  },
})

defineEmits(['toggle-details'])
</script>

<template>
  <div v-if="run" class="run-status" :class="{ running: run.status === 'running' }">
    <div class="run-meta">
      <span class="check" aria-hidden="true">
        <svg viewBox="0 0 24 24">
          <path d="m5 12 4 4 10-10" />
        </svg>
      </span>
      <span>{{ run.status }}</span>
      <span class="dot" aria-hidden="true"></span>
      <span v-if="run.stop_reason">{{ run.stop_reason }}</span>
      <span v-if="run.stop_reason" class="dot" aria-hidden="true"></span>
      <code>{{ run.run_id }}</code>
    </div>
    <button type="button" :aria-expanded="expanded" :disabled="detailsDisabled" @click="$emit('toggle-details')">
      {{ expanded ? 'Hide details' : 'View details' }}
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path v-if="expanded" d="m18 15-6-6-6 6" />
        <path v-else d="m9 6 6 6-6 6" />
      </svg>
    </button>
  </div>
</template>
