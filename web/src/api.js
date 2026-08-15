async function request(path, options = {}) {
  const hasBody = options.body !== undefined
  const headers = new Headers(options.headers)

  if (hasBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(path, {
    ...options,
    headers,
    body: hasBody ? JSON.stringify(options.body) : undefined,
  })
  const data = await readJson(response)

  if (!response.ok) {
    throw buildResponseError(response, data)
  }

  return data
}

function buildResponseError(response, data) {
  const detail = data?.detail
  const message = detail?.message ?? (typeof detail === 'string' ? detail : response.statusText)
  const error = new Error(message || 'Request failed')

  error.status = response.status
  error.code = detail?.code
  error.detail = detail

  return error
}

async function readJson(response) {
  const text = await response.text()

  if (!text) {
    return null
  }

  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

function withCwd(path, cwd) {
  const params = new URLSearchParams({ cwd })

  return `${path}?${params.toString()}`
}

function parseSseBlock(block) {
  const lines = block.split('\n')
  const data = []
  let event = ''

  for (const line of lines) {
    if (!line || line.startsWith(':')) {
      continue
    }

    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      data.push(line.slice(5).replace(/^ /, ''))
    }
  }

  if (!event) {
    return null
  }

  try {
    return { event, data: data.length > 0 ? JSON.parse(data.join('\n')) : null }
  } catch {
    const error = new Error('The agent stream could not be read correctly.')

    error.code = 'STREAM_PARSE_ERROR'
    throw error
  }
}

function streamError(data) {
  const error = new Error(data?.message || 'The agent stream failed.')

  error.code = data?.code
  error.detail = data

  return error
}

export function healthCheck() {
  return request('/api/health')
}

export function listSessions(cwd) {
  return request(withCwd('/api/sessions', cwd))
}

export function getSession(cwd, sessionId) {
  return request(withCwd(`/api/sessions/${encodeURIComponent(sessionId)}`, cwd))
}

export function createSession(payload) {
  return request('/api/sessions', {
    method: 'POST',
    body: payload,
  })
}

export function sendMessage(sessionId, payload) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: 'POST',
    body: payload,
  })
}

export async function sendMessageStream(sessionId, payload, onEvent = () => {}) {
  const response = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/messages/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw buildResponseError(response, await readJson(response))
  }

  if (!response.body) {
    const error = new Error('The agent stream ended before completion.')

    error.code = 'STREAM_INCOMPLETE'
    throw error
  }

  const decoder = new TextDecoder()
  const reader = response.body.getReader()
  let buffer = ''
  let finalPayload = null

  function handleBlock(block) {
    const parsed = parseSseBlock(block)

    if (!parsed) {
      return
    }

    if (parsed.event === 'error') {
      throw streamError(parsed.data)
    }

    if (parsed.event === 'run_started' || parsed.event === 'trace' || parsed.event === 'final') {
      onEvent({ type: parsed.event, data: parsed.data })
    }

    if (parsed.event === 'final') {
      finalPayload = parsed.data
    }
  }

  while (true) {
    const { value, done } = await reader.read()

    if (done) {
      break
    }

    buffer += decoder.decode(value, { stream: true })
    buffer = buffer.replace(/\r\n/g, '\n')

    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      handleBlock(block)
      boundary = buffer.indexOf('\n\n')
    }
  }

  buffer += decoder.decode()
  buffer = buffer.replace(/\r\n/g, '\n')

  if (buffer.trim()) {
    handleBlock(buffer)
  }

  if (!finalPayload) {
    const error = new Error('The agent stream ended before completion.')

    error.code = 'STREAM_INCOMPLETE'
    throw error
  }

  return finalPayload
}

export function getRun(cwd, runId) {
  return request(withCwd(`/api/runs/${encodeURIComponent(runId)}`, cwd))
}

export function getRunTrace(cwd, runId) {
  return request(withCwd(`/api/runs/${encodeURIComponent(runId)}/trace`, cwd))
}
