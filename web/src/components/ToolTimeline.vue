<script setup>
defineProps({
  events: {
    type: Array,
    default: () => [],
  },
  loading: {
    type: Boolean,
    default: false,
  },
  error: {
    type: String,
    default: '',
  },
  expanded: {
    type: Boolean,
    default: false,
  },
  title: {
    type: String,
    default: 'Execution trace',
  },
  toggleable: {
    type: Boolean,
    default: true,
  },
})

defineEmits(['toggle'])

function eventTitle(event) {
  return event.tool_name || event.summary || event.event_type || 'Trace event'
}

function eventNote(event) {
  if (event.tool_name) {
    return event.target_path || ''
  }
  return event.summary && event.summary !== eventTitle(event) ? event.summary : ''
}

function eventTime(event) {
  if (!event.timestamp) {
    return ''
  }

  const date = new Date(event.timestamp)
  if (Number.isNaN(date.getTime())) {
    return ''
  }

  return date.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function statusText(event) {
  const parts = []

  if (event.status) {
    parts.push(event.status)
  }
  if (event.duration_ms !== undefined && event.duration_ms !== null) {
    parts.push(`${event.duration_ms} ms`)
  }
  if (event.tool_error_code) {
    parts.push(event.tool_error_code)
  }

  return parts.join(' · ')
}

function isErrorEvent(event) {
  return Boolean(event.tool_error_code) || ['error', 'failed', 'rejected'].includes(String(event.status || '').toLowerCase())
}

function isSuccessEvent(event) {
  return ['ok', 'completed'].includes(String(event.status || '').toLowerCase())
}

function eventClass(event) {
  return {
    success: isSuccessEvent(event),
    error: isErrorEvent(event),
    changed: event.workspace_changed === true,
  }
}

function riskClass(event) {
  return `risk-${String(event.risk_level || '').toLowerCase()}`
}

function affectedPaths(event) {
  return Array.isArray(event.affected_paths) ? event.affected_paths.slice(0, 3) : []
}

function affectedMore(event) {
  return Array.isArray(event.affected_paths) && event.affected_paths.length > 3
    ? event.affected_paths.length - 3
    : 0
}
</script>

<template>
  <section class="tool-timeline">
    <div class="trace-head">
      <h3>{{ title }}</h3>
      <button v-if="toggleable" type="button" :aria-expanded="expanded" @click="$emit('toggle')">
        {{ expanded ? 'Hide trace' : 'Show trace' }}
      </button>
    </div>

    <div v-if="expanded" class="trace-body">
      <div v-if="loading" class="trace-loading">
        <span aria-hidden="true"></span>
        Loading execution trace…
      </div>
      <p v-else-if="error" class="trace-error">{{ error }}</p>
      <p v-else-if="events.length === 0" class="trace-empty">
        No trace events recorded for this run.
      </p>
      <ol v-else class="trace-list">
        <li
          v-for="event in events"
          :key="event.index"
          class="trace-item"
          :class="eventClass(event)"
        >
          <span class="trace-dot" aria-hidden="true"></span>
          <div class="trace-content">
            <div class="trace-title-row">
              <strong :class="{ mono: event.tool_name }">{{ eventTitle(event) }}</strong>
              <time v-if="eventTime(event)">{{ eventTime(event) }}</time>
            </div>
            <p v-if="eventNote(event)" class="trace-note">{{ eventNote(event) }}</p>
            <div class="trace-meta">
              <span v-if="statusText(event)" :class="{ error: isErrorEvent(event), success: isSuccessEvent(event) }">
                {{ statusText(event) }}
              </span>
              <span v-if="event.risk_level" class="trace-badge" :class="riskClass(event)">
                {{ event.risk_level }}
              </span>
              <span v-if="event.workspace_changed === true" class="trace-badge changed">
                Workspace changed
              </span>
              <span v-if="event.read_only === true" class="trace-badge">Read-only</span>
            </div>
            <div v-if="affectedPaths(event).length" class="affected-paths">
              <span>Affected</span>
              <code v-for="path in affectedPaths(event)" :key="path">{{ path }}</code>
              <em v-if="affectedMore(event)">+{{ affectedMore(event) }} more</em>
            </div>
          </div>
        </li>
      </ol>
    </div>
  </section>
</template>
