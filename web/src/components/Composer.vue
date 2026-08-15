<script setup>
const draft = defineModel('draft', { type: String, default: '' })
const allowWrite = defineModel('allowWrite', { type: Boolean, default: true })

defineProps({
  canSend: {
    type: Boolean,
    default: false,
  },
  sending: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['send'])

function handleKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey) {
    return
  }

  event.preventDefault()
  emit('send')
}
</script>

<template>
  <form class="composer" @submit.prevent="emit('send')">
    <textarea
      v-model="draft"
      rows="3"
      placeholder="Ask Code Agent to inspect or change this repository..."
      @keydown="handleKeydown"
    ></textarea>

    <div class="composer-footer">
      <label class="toggle-row">
        <input v-model="allowWrite" type="checkbox" />
        <span class="toggle" aria-hidden="true"></span>
        <span>Allow code changes</span>
      </label>

      <div class="composer-actions">
        <button class="icon-button" type="button" aria-label="Attach file">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m8.6 12.3 5.8-5.8a3.1 3.1 0 0 1 4.4 4.4l-7.3 7.3a4.5 4.5 0 0 1-6.4-6.4l7.2-7.2" />
          </svg>
        </button>
        <button class="icon-button" type="button" aria-label="Insert code">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m8.5 8-4 4 4 4" />
            <path d="m15.5 8 4 4-4 4" />
            <path d="m13.5 5-3 14" />
          </svg>
        </button>
        <button class="send-button" type="submit" :disabled="!canSend">
          {{ sending ? 'Working…' : 'Send' }}
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M7 17 17 7" />
            <path d="M9 7h8v8" />
          </svg>
        </button>
      </div>
    </div>
  </form>
</template>
