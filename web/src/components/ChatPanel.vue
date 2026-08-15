<script setup>
import { nextTick, ref, watch } from 'vue'
import MarkdownRenderer from './MarkdownRenderer.vue'
import RunDetails from './RunDetails.vue'
import RunStatus from './RunStatus.vue'
import ToolTimeline from './ToolTimeline.vue'

const panel = ref(null)

const props = defineProps({
  messages: {
    type: Array,
    required: true,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  sending: {
    type: Boolean,
    default: false,
  },
  workspaceOpened: {
    type: Boolean,
    default: false,
  },
  hasSessions: {
    type: Boolean,
    default: false,
  },
  error: {
    type: String,
    default: '',
  },
  sendError: {
    type: String,
    default: '',
  },
  canRetry: {
    type: Boolean,
    default: false,
  },
  currentRun: {
    type: Object,
    default: null,
  },
  runDetails: {
    type: Object,
    default: null,
  },
  loadingRun: {
    type: Boolean,
    default: false,
  },
  runError: {
    type: String,
    default: '',
  },
  expandedRunId: {
    type: String,
    default: null,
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
  liveTraceVisible: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['retry', 'toggle-run-details', 'toggle-run-trace'])

watch(
  () => [props.messages.length, props.sending, props.currentRun],
  () => scrollToBottom(),
)

function scrollToBottom() {
  nextTick(() => {
    if (panel.value) {
      panel.value.scrollTop = panel.value.scrollHeight
    }
  })
}

function messageName(role) {
  return role === 'user' ? 'You' : 'Code Agent'
}

function messageClass(role) {
  return role === 'user' ? 'user-message' : 'assistant-message'
}

function messageTime(message) {
  if (!message.created_at) {
    return ''
  }

  return new Date(message.created_at).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  })
}
</script>

<template>
  <div ref="panel" class="chat-panel">
    <div v-if="loading" class="empty-state">
      <span class="empty-icon" aria-hidden="true"></span>
      <strong>Loading conversation…</strong>
    </div>
    <div v-else-if="error" class="empty-state">
      <span class="empty-icon" aria-hidden="true"></span>
      <strong>{{ error }}</strong>
    </div>
    <div v-else-if="!workspaceOpened" class="empty-state">
      <span class="empty-icon" aria-hidden="true"></span>
      <strong>Open a workspace to start.</strong>
    </div>
    <div v-else-if="!hasSessions" class="empty-state">
      <span class="empty-icon" aria-hidden="true"></span>
      <strong>No tasks yet</strong>
      <p>Create a new task to start working in this repository.</p>
    </div>
    <div v-else-if="messages.length === 0" class="empty-state">
      <span class="empty-icon" aria-hidden="true"></span>
      <strong>New task</strong>
      <p>This conversation is empty.</p>
    </div>
    <div v-else class="conversation">
      <article
        v-for="(message, index) in messages"
        :key="`${message.role}-${message.created_at || index}`"
        class="message"
        :class="messageClass(message.role)"
      >
        <div class="message-head">
          <span
            v-if="message.role === 'assistant'"
            class="avatar agent-avatar"
            aria-hidden="true"
          >
            <span></span>
          </span>
          <span v-else class="avatar user-avatar" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M12 12.2a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z" />
              <path d="M4.8 20a7.2 7.2 0 0 1 14.4 0" />
            </svg>
          </span>
          <strong>{{ messageName(message.role) }}</strong>
          <time>{{ messageTime(message) }}</time>
        </div>

        <p v-if="message.role === 'user'" class="message-content">{{ message.content }}</p>
        <MarkdownRenderer v-else class="assistant-markdown" :content="message.content" />
      </article>
      <div v-if="sending" class="working-state">
        <span aria-hidden="true"></span>
        Code Agent is working…
      </div>
      <ToolTimeline
        v-if="liveTraceVisible && traceEvents.length > 0"
        class="live-timeline"
        title="Live execution"
        :events="traceEvents"
        :expanded="true"
        :toggleable="false"
      />
      <div v-if="sendError" class="send-error">
        <span>{{ sendError }}</span>
        <button v-if="canRetry" type="button" @click="emit('retry')">Retry</button>
      </div>
      <RunStatus
        :run="currentRun"
        :expanded="expandedRunId === currentRun?.run_id"
        :details-disabled="sending"
        @toggle-details="emit('toggle-run-details', currentRun)"
      />
      <RunDetails
        v-if="expandedRunId === currentRun?.run_id"
        :details="runDetails"
        :loading="loadingRun"
        :error="runError"
        :trace-events="traceEvents"
        :loading-trace="loadingTrace"
        :trace-error="traceError"
        :trace-expanded="traceExpanded"
        @toggle-trace="emit('toggle-run-trace', currentRun)"
      />
    </div>
  </div>
</template>
