// One request per connection. Only retry operations the server can replay
// safely. Never put the device token, typed answers or a login code in a URL.
const reads = new Set([
  'parent/dashboard',
  'me',
  'attempts',
  'words',
  'catalogue',
  'starter',
  'stats',
  'push',
])
const posts = new Set([
  'practice/today',
  'practice/today/start',
  'practice/pack',
  'practice/sync',
  'parts',
  'logout',
])

export function replayable(path: string, body?: unknown) {
  return (
    typeof WebSocket !== 'undefined' &&
    typeof DecompressionStream !== 'undefined' &&
    (body === undefined ? reads.has(path.split('?')[0]) : posts.has(path))
  )
}

export function retryAddress(api: URL, enabled: boolean) {
  if (!enabled) return ''
  const secure =
    api.protocol === 'https:' &&
    (api.hostname.endsWith('.modal.run') || api.hostname.endsWith('.containerapps.ru'))
  const local =
    api.protocol === 'http:' && api.hostname === '127.0.0.1' && location.hostname === api.hostname
  if (!secure && !local) return ''
  const endpoint = new URL(api.href + '/channel')
  endpoint.protocol = secure ? 'wss:' : 'ws:'
  return endpoint.href
}

export function reconnect(url: string, path: string, body: unknown, token: string, signal: AbortSignal) {
  return new Promise<Response>((resolve, reject) => {
    if (!url || signal.aborted || !replayable(path, body)) return reject(Error('Unavailable'))
    const socket = new WebSocket(url)
    socket.binaryType = 'arraybuffer'
    function release() {
      signal.removeEventListener('abort', fail)
      socket.onopen = socket.onclose = socket.onerror = socket.onmessage = null
      socket.close()
    }
    function fail() {
      release()
      reject(Error('Connection closed'))
    }
    signal.addEventListener('abort', fail, { once: true })
    socket.onopen = () => {
      try {
        socket.send(JSON.stringify({ path, body, token }))
      } catch {
        fail()
      }
    }
    socket.onerror = socket.onclose = fail
    socket.onmessage = (event) => {
      try {
        const bytes: ArrayBuffer = event.data
        const status = Number(new TextDecoder().decode(bytes.slice(0, 3)))
        if (!Number.isInteger(status) || status < 200 || status > 599) return fail()
        const stream = new Blob([bytes.slice(3)]).stream().pipeThrough(new DecompressionStream('gzip'))
        release()
        resolve(new Response(stream, { status }))
      } catch {
        fail()
      }
    }
  })
}
