<script setup>
defineProps({
  sessions: {
    type: Array,
    required: true,
  },
  activeSessionId: {
    type: String,
    default: null,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  creatingSession: {
    type: Boolean,
    default: false,
  },
  disabled: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['select-session', 'new-task'])

function sessionTitle(session) {
  return session.preview || 'New task'
}

function sessionTime(session) {
  if (!session.updated_at) {
    return ''
  }

  return new Date(session.updated_at).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
  })
}
</script>

<template>
  <aside class="sidebar">
    <button class="new-task" :disabled="creatingSession || disabled" @click="emit('new-task')">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 5v14" />
        <path d="M5 12h14" />
      </svg>
      {{ creatingSession ? 'Creating…' : 'New Task' }}
    </button>

    <div class="section-label">Sessions</div>
    <p v-if="loading" class="sidebar-note">Loading sessions…</p>
    <nav class="session-list" aria-label="Sessions">
      <button
        v-for="session in sessions"
        :key="session.session_id"
        class="session-item"
        :class="{ active: session.session_id === activeSessionId }"
        :disabled="disabled"
        @click="emit('select-session', session.session_id)"
      >
        <span class="session-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <path d="M5 6.8A2.8 2.8 0 0 1 7.8 4h8.4A2.8 2.8 0 0 1 19 6.8v5.9a2.8 2.8 0 0 1-2.8 2.8H11l-4.1 3.2v-3.2A2.8 2.8 0 0 1 5 12.7V6.8Z" />
          </svg>
        </span>
        <span class="session-copy">
          <span class="session-title">{{ sessionTitle(session) }}</span>
          <span class="session-time">{{ sessionTime(session) }}</span>
        </span>
        <span class="session-more" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <path d="M6 12h.01" />
            <path d="M12 12h.01" />
            <path d="M18 12h.01" />
          </svg>
        </span>
      </button>
    </nav>

    <button class="settings">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6Z" />
        <path d="M19 13.1v-2.2l-2-.5a7 7 0 0 0-.7-1.7l1-1.8-1.6-1.6-1.8 1a7.8 7.8 0 0 0-1.8-.7L11.6 3H9.4l-.5 2a7.8 7.8 0 0 0-1.8.7l-1.8-1-1.6 1.6 1 1.8a7 7 0 0 0-.7 1.7l-2 .5v2.2l2 .5a7 7 0 0 0 .7 1.7l-1 1.8 1.6 1.6 1.8-1a7.8 7.8 0 0 0 1.8.7l.5 2h2.2l.5-2a7.8 7.8 0 0 0 1.8-.7l1.8 1 1.6-1.6-1-1.8a7 7 0 0 0 .7-1.7l2-.5Z" />
      </svg>
      Settings
    </button>
  </aside>
</template>
