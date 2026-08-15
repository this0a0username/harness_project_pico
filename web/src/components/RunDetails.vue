<script setup>
import { computed } from 'vue'
import ToolTimeline from './ToolTimeline.vue'

const props = defineProps({
  details: {
    type: Object,
    default: null,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  error: {
    type: String,
    default: '',
  },
  traceEvents: {
    type: Array,
    default: () => [],
  },
  loadingTrace: {
    type: Boolean,
    default: false,
  },
  traceError: {
    type: String,
    default: '',
  },
  traceExpanded: {
    type: Boolean,
    default: false,
  },
})

defineEmits(['toggle-trace'])

const taskState = computed(() => props.details?.task_state ?? {})
const report = computed(() => props.details?.report ?? {})

const taskRows = computed(() => pickRows(taskState.value, [
  ['Status', 'status'],
  ['Stop reason', 'stop_reason'],
  ['Run ID', 'run_id'],
  ['Task ID', 'task_id'],
]))

const reportRows = computed(() => pickRows(report.value, [
  ['Status', 'status'],
  ['Stop reason', 'stop_reason'],
  ['Resume status', 'resume_status'],
  ['Attempts', 'attempts'],
  ['Checkpoint', 'checkpoint_id'],
  ['Memory index', 'memory_index_backend'],
  ['Memory dirty', 'memory_index_dirty'],
  ['Index sync failures', 'memory_index_sync_failures'],
  ['Tool steps', 'tool_steps'],
]))

const finalAnswer = computed(() => report.value.final_answer || taskState.value.final_answer || '')

function pickRows(source, fields) {
  return fields
    .map(([label, key]) => ({ label, key, value: source[key] }))
    .filter((row) => hasValue(row.value))
    .map((row) => ({ ...row, value: formatValue(row.value) }))
}

function hasValue(value) {
  return value !== undefined && value !== null && value !== ''
}

function formatValue(value) {
  if (Array.isArray(value)) {
    return String(value.length)
  }

  if (typeof value === 'boolean') {
    return value ? 'true' : 'false'
  }

  if (typeof value === 'object') {
    return JSON.stringify(value)
  }

  return String(value)
}
</script>

<template>
  <section class="run-details" aria-label="Run details">
    <div class="run-details-head">
      <strong>Run details</strong>
      <span v-if="loading">Loading run details…</span>
    </div>

    <p v-if="error" class="run-details-error">{{ error }}</p>

    <template v-else-if="details">
      <dl v-if="taskRows.length" class="run-details-grid">
        <div v-for="row in taskRows" :key="`task-${row.key}`">
          <dt>{{ row.label }}</dt>
          <dd :class="{ mono: row.key.endsWith('_id') }">{{ row.value }}</dd>
        </div>
      </dl>

      <div class="run-report">
        <h3>Report</h3>
        <dl v-if="reportRows.length" class="run-details-grid">
          <div v-for="row in reportRows" :key="`report-${row.key}`">
            <dt>{{ row.label }}</dt>
            <dd :class="{ mono: row.key.endsWith('_id') }">{{ row.value }}</dd>
          </div>
        </dl>
        <p v-if="finalAnswer" class="run-final-answer">{{ finalAnswer }}</p>
        <p v-if="!reportRows.length && !finalAnswer" class="run-details-muted">
          No report summary is available.
        </p>
      </div>

      <ToolTimeline
        :events="traceEvents"
        :loading="loadingTrace"
        :error="traceError"
        :expanded="traceExpanded"
        @toggle="$emit('toggle-trace')"
      />
    </template>
  </section>
</template>
