<script setup>
import { computed, nextTick, ref } from 'vue'
import { createSession, getRun, getRunTrace, getSession, listSessions, sendMessageStream } from './api'
import Sidebar from './components/Sidebar.vue'
import ChatPanel from './components/ChatPanel.vue'
import Composer from './components/Composer.vue'

const workspaceDraft = ref('')
const cwd = ref('')
const sessions = ref([])
const activeSessionId = ref(null)
const messages = ref([])
const allowWrite = ref(false)
const draft = ref('')
const loadingSessions = ref(false)
const loadingSession = ref(false)
const creatingSession = ref(false)
const sending = ref(false)
const sendError = ref('')
const retryMessage = ref('')
const currentRun = ref(null)
const runDetails = ref(null)
const loadingRun = ref(false)
const runError = ref('')
const expandedRunId = ref(null)
const traceEvents = ref([])
const loadingTrace = ref(false)
const traceError = ref('')
const traceExpanded = ref(false)
const loadedTraceRunId = ref(null)
const workspaceError = ref('')
const sessionError = ref('')

const canSend = computed(() => Boolean(
  cwd.value
    && activeSessionId.value
    && draft.value.trim()
    && !sending.value,
))

async function openWorkspace() {
  if (sending.value) {
    return
  }

  const nextCwd = workspaceDraft.value.trim()

  if (!nextCwd) {
    workspaceError.value = 'Enter a workspace path.'
    return
  }

  loadingSessions.value = true
  workspaceError.value = ''
  sessionError.value = ''
  sendError.value = ''
  retryMessage.value = ''
  clearRunState()

  try {
    const result = await listSessions(nextCwd)

    cwd.value = nextCwd
    sessions.value = result
    activeSessionId.value = null
    messages.value = []
    // Code modification permission resets between task contexts.
    allowWrite.value = false

    if (result.length > 0) {
      await selectSession(result[0].session_id, nextCwd)
    }
  } catch (error) {
    workspaceError.value = getUserErrorMessage(error)
  } finally {
    loadingSessions.value = false
  }
}

function getUserErrorMessage(error) {
  switch (error.code) {
    case 'INVALID_WORKSPACE':
      return 'Workspace directory is invalid or unavailable.'
    case 'SESSION_NOT_FOUND':
      return 'This task no longer exists.'
    case 'RUN_NOT_FOUND':
      return 'Run details are no longer available.'
    case 'SESSION_BUSY':
      return 'This session is already running. Try again when it finishes.'
    case 'MODEL_ERROR':
      return 'Model request failed. Check the model configuration and try again.'
    case 'STREAM_PARSE_ERROR':
      return 'The agent stream could not be read correctly.'
    case 'STREAM_INCOMPLETE':
      return 'The agent stream ended before completion.'
    default:
      if (!error?.status) {
        return 'Cannot connect to the local agent service.'
      }
      if (error.status === 422) {
        return 'The request is invalid. Check the input and try again.'
      }
      return error.message || 'Something went wrong. Try again.'
  }
}

function clearRunState({ clearCurrent = true } = {}) {
  if (clearCurrent) {
    currentRun.value = null
  }
  runDetails.value = null
  loadingRun.value = false
  runError.value = ''
  expandedRunId.value = null
  traceEvents.value = []
  loadingTrace.value = false
  traceError.value = ''
  traceExpanded.value = false
  loadedTraceRunId.value = null
}

async function refreshSessionSummaries() {
  if (!cwd.value) {
    return []
  }

  const result = await listSessions(cwd.value)
  sessions.value = result
  return result
}

async function recoverMissingSession() {
  activeSessionId.value = null
  messages.value = []
  clearRunState()
  retryMessage.value = ''

  const result = await refreshSessionSummaries()
  if (result.length > 0) {
    await selectSession(result[0].session_id)
  }
}

async function selectSession(sessionId, workspace = cwd.value) {
  if (sending.value || !workspace || !sessionId) {
    return
  }

  loadingSession.value = true
  sessionError.value = ''
  sendError.value = ''
  retryMessage.value = ''
  clearRunState()

  try {
    const result = await getSession(workspace, sessionId)

    activeSessionId.value = sessionId
    messages.value = result.messages ?? []
    // Code modification permission resets between task contexts.
    allowWrite.value = false
  } catch (error) {
    sessionError.value = getUserErrorMessage(error)
    if (error.code === 'SESSION_NOT_FOUND') {
      await recoverMissingSession()
    } else {
      messages.value = []
    }
  } finally {
    loadingSession.value = false
  }
}

async function startNewTask() {
  if (sending.value) {
    return
  }

  if (!cwd.value) {
    workspaceError.value = 'Open a workspace first.'
    return
  }

  creatingSession.value = true
  workspaceError.value = ''
  sessionError.value = ''
  sendError.value = ''
  retryMessage.value = ''
  clearRunState()

  try {
    const result = await createSession({ cwd: cwd.value })
    const sessionId = result.session_id

    sessions.value = await listSessions(cwd.value)
    activeSessionId.value = sessionId
    messages.value = []
    // Code modification permission resets between task contexts.
    allowWrite.value = false
  } catch (error) {
    workspaceError.value = getUserErrorMessage(error)
  } finally {
    creatingSession.value = false
  }
}

async function submitMessage() {
  const message = draft.value.trim()

  if (!cwd.value || !activeSessionId.value || !message || sending.value) {
    return
  }

  messages.value = [
    ...messages.value,
    {
      role: 'user',
      content: message,
      created_at: new Date().toISOString(),
    },
  ]
  draft.value = ''
  sending.value = true
  sendError.value = ''
  retryMessage.value = ''
  clearRunState()
  await nextTick()

  try {
    const result = await sendMessageStream(
      activeSessionId.value,
      {
        cwd: cwd.value,
        message,
        allow_write: allowWrite.value,
      },
      handleStreamEvent,
    )

    if (result.answer !== undefined) {
      messages.value = [
        ...messages.value,
        {
          role: 'assistant',
          content: result.answer,
          created_at: new Date().toISOString(),
        },
      ]
    }

    currentRun.value = {
      run_id: result.run_id,
      task_id: result.task_id,
      status: result.status,
      stop_reason: result.stop_reason,
    }
    traceExpanded.value = false
    loadedTraceRunId.value = result.run_id
    await refreshSessionSummaries()
  } catch (error) {
    sendError.value = getUserErrorMessage(error)
    retryMessage.value = message
    loadedTraceRunId.value = null
    if (currentRun.value?.status === 'running') {
      currentRun.value = null
    }

    if (error.code === 'SESSION_NOT_FOUND') {
      await recoverMissingSession()
    } else if (error.code === 'MODEL_ERROR') {
      await refreshSessionSummaries()
    }
  } finally {
    sending.value = false
  }
}

function handleStreamEvent(event) {
  if (event.type === 'run_started') {
    currentRun.value = {
      run_id: event.data.run_id,
      task_id: event.data.task_id,
      status: 'running',
      stop_reason: null,
    }
    return
  }

  if (event.type === 'trace') {
    traceEvents.value = [...traceEvents.value, event.data]
  }
}

async function toggleRunDetails(run) {
  if (sending.value || !run?.run_id || !cwd.value) {
    return
  }

  if (expandedRunId.value === run.run_id) {
    expandedRunId.value = null
    return
  }

  expandedRunId.value = run.run_id
  runError.value = ''

  if (runDetails.value?.run_id === run.run_id) {
    return
  }

  loadingRun.value = true
  runDetails.value = null

  try {
    runDetails.value = await getRun(cwd.value, run.run_id)
  } catch (error) {
    runError.value = getUserErrorMessage(error)
  } finally {
    loadingRun.value = false
  }
}

async function toggleRunTrace(run) {
  if (!run?.run_id || !cwd.value) {
    return
  }

  if (traceExpanded.value) {
    traceExpanded.value = false
    return
  }

  traceExpanded.value = true
  traceError.value = ''

  if (loadedTraceRunId.value === run.run_id) {
    return
  }

  loadingTrace.value = true
  traceEvents.value = []

  try {
    const result = await getRunTrace(cwd.value, run.run_id)

    traceEvents.value = result.events ?? []
    loadedTraceRunId.value = run.run_id
  } catch (error) {
    traceError.value = getUserErrorMessage(error)
  } finally {
    loadingTrace.value = false
  }
}

function restoreFailedMessage() {
  if (!retryMessage.value) {
    return
  }

  draft.value = retryMessage.value
  sendError.value = ''
  retryMessage.value = ''
  allowWrite.value = false
}
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true">
          <span></span>
        </span>
        <span class="brand-name">Code Agent</span>
      </div>

      <form class="workspace" @submit.prevent="openWorkspace">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 7.5h5.2l1.6 1.8H20v8.2a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-10Z" />
          <path d="M4 7.5V6.8a2 2 0 0 1 2-2h4l1.8 2h6.2a2 2 0 0 1 2 2v.5" />
        </svg>
        <input
          v-model="workspaceDraft"
          aria-label="Workspace path"
          placeholder="H:/coding/PICO"
          :disabled="sending"
        />
        <button class="workspace-open" type="submit" :disabled="loadingSessions || sending">
          {{ loadingSessions ? 'Opening…' : 'Open' }}
        </button>
        <span v-if="workspaceError" class="workspace-error">{{ workspaceError }}</span>
      </form>

      <div class="top-controls">
        <button class="small-select">
          main
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m7 10 5 5 5-5" />
          </svg>
        </button>
        <button class="small-select">
          OpenAI
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m7 10 5 5 5-5" />
          </svg>
        </button>
      </div>
    </header>

    <main class="workspace-shell">
      <Sidebar
        :sessions="sessions"
        :active-session-id="activeSessionId"
        :loading="loadingSessions"
        :creating-session="creatingSession"
        :disabled="sending"
        @select-session="selectSession"
        @new-task="startNewTask"
      />
      <section class="main-panel">
        <ChatPanel
          :messages="messages"
          :loading="loadingSession"
          :sending="sending"
          :workspace-opened="Boolean(cwd)"
          :has-sessions="sessions.length > 0"
          :error="sessionError"
          :send-error="sendError"
          :can-retry="Boolean(retryMessage)"
          :current-run="currentRun"
          :run-details="runDetails"
          :loading-run="loadingRun"
          :run-error="runError"
          :expanded-run-id="expandedRunId"
          :trace-events="traceEvents"
          :loading-trace="loadingTrace"
          :trace-error="traceError"
          :trace-expanded="traceExpanded"
          :live-trace-visible="sending && Boolean(currentRun)"
          @retry="restoreFailedMessage"
          @toggle-run-details="toggleRunDetails"
          @toggle-run-trace="toggleRunTrace"
        />
        <Composer
          v-model:draft="draft"
          v-model:allow-write="allowWrite"
          :can-send="canSend"
          :sending="sending"
          @send="submitMessage"
        />
      </section>
    </main>
  </div>
</template>
