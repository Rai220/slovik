import { openDB } from 'idb'
import { retryAddress, replayable, reconnect } from './reconnect'
export const role: 'parent' | 'child' = /\/parent\/(?:(?:index|update)\.html)?$/.test(location.pathname)
  ? 'parent'
  : 'child'
// Preserve existing sign-ins on the original path. Other forks on the same Pages
// origin must not share offline queues, tokens or logout broadcasts accidentally.
const project = new URL('../', location.href).pathname
const storeRole = project === '/slovik/' ? role : project + ':' + role
export const database = openDB('slovik-v1-' + storeRole, 1, {
  upgrade(db) {
    db.createObjectStore('state')
  },
})
export async function get<T>(key: string): Promise<T | undefined> {
  return (await database).get('state', key)
}
export async function put(key: string, value: unknown) {
  await (await database).put('state', value, key)
}
export async function forget(key: string) {
  await (await database).delete('state', key)
}
export type Login = { token: string; role: string; device_id: number; child_id: number | null }
export class Failure extends Error {
  constructor(
    public status: number,
    message: string,
    public data?: unknown,
  ) {
    super(message)
  }
}
let endpoint = ''
let retryURL = ''
export async function address(signal?: AbortSignal) {
  if (!endpoint) {
    // A previous service worker can still be serving an outdated config.json.
    // The production document always identifies the API allowed by its own CSP.
    const meta = document.querySelector<HTMLMetaElement>('meta[name="slovik-api"]')
    let config
    if (meta) config = { api: meta.content, channel: meta.dataset.channel === 'true' }
    else {
      const r = await fetch('../config.json', { cache: 'no-cache', credentials: 'omit', signal })
      if (!r.ok) throw Error('config')
      config = await r.json()
    }
    const url = new URL(config.api)
    if (
      url.protocol !== 'https:' &&
      !(location.hostname === '127.0.0.1' || location.hostname === 'localhost')
    )
      throw Error('HTTPS')
    retryURL = retryAddress(url, config.channel === true)
    endpoint = url.href
  }
  return endpoint
}
const channel =
  typeof BroadcastChannel === 'undefined' ? undefined : new BroadcastChannel('slovik-auth-' + storeRole)
channel?.addEventListener('message', () => location.reload())
let boundDevice: number | undefined
export function bindSession(session: Login, announce = false) {
  boundDevice = session.device_id
  if (announce) channel?.postMessage('login')
}
let clearing = false
export async function clearSession() {
  if (clearing) return
  clearing = true
  if (role === 'child') {
    try {
      const reg = await navigator.serviceWorker?.getRegistration()
      const sub = await reg?.pushManager?.getSubscription()
      await sub?.unsubscribe()
      if (navigator.clearAppBadge) await navigator.clearAppBadge()
    } catch {
      /* The server also removes all subscriptions on revocation. */
    }
  }
  await (await database).clear('state')
  channel?.postMessage('logout')
  location.replace(location.pathname)
}
export async function logout() {
  try {
    await post('logout', {})
  } catch (e) {
    if (e instanceof Failure && e.status === 401) return
    throw e
  }
  await clearSession()
}
type Segments = { _parts: string; count: number; data: string }

// The default path is a single compressed JSON response. Reassemble the
// occasional oversized response from the exact same authenticated snapshot.
async function assemble({ _parts: key, count, data }: Segments) {
  if (!Number.isInteger(count) || count < 1 || count > 256) throw new Failure(0, 'Ошибка загрузки')
  const pieces = [data]
  let next = 1
  async function worker() {
    while (next < count) {
      const index = next++
      pieces[index] = (await request<{ data: string }>('parts', { key, index })).data
    }
  }
  await Promise.all(Array.from({ length: Math.min(count - 1, 3) }, worker))
  const bytes = pieces.map((s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)))
  const stream = new Blob(bytes).stream().pipeThrough(new DecompressionStream('gzip'))
  return await new Response(stream).json()
}

let reconnectUntil = 0
let lastResponse = 0

export async function request<T>(path: string, body?: unknown, key?: string): Promise<T> {
  const retryLogin = path === 'login' && key?.startsWith('login-')
  const safe = body === undefined || path === 'practice/pack' || path === 'parts' || retryLogin
  const alternate = !key && replayable(path, body)
  const preferSocket = alternate && !!retryURL && Date.now() < reconnectUntil
  // HTTPS can keep reusing an unresponsive connection. After a successful
  // switch, give a dropped handshake one fresh attempt before returning to it.
  try {
    return await send<T>(
      path,
      body,
      key,
      preferSocket ? 3500 : alternate ? 3000 : safe ? 10000 : 20000,
      preferSocket,
    )
  } catch (e) {
    if (!offline(e) || !navigator.onLine) throw e
    if (alternate && retryURL) {
      try {
        return await send<T>(path, body, key, preferSocket ? 5000 : 7000, true)
      } catch (retryError) {
        if (!offline(retryError) || !navigator.onLine) throw retryError
        reconnectUntil = 0
      }
    }
    if (!safe && !preferSocket) throw e
    return await send<T>(path, body, key, 10000)
  }
}
async function send<T>(
  path: string,
  body?: unknown,
  key?: string,
  timeout = 20000,
  socket = false,
): Promise<T> {
  const session = ['login', 'family-invites/check', 'family-invites/activate'].includes(path)
    ? undefined
    : await get<Login>('login')
  if (session && boundDevice !== undefined && session.device_id !== boundDevice) {
    location.reload()
    throw new Failure(409, 'В другой вкладке изменился профиль. Обновите приложение.')
  }
  const headers: Record<string, string> = {}
  if (session && typeof DecompressionStream !== 'undefined' && path !== 'parts')
    headers.Accept = 'application/json, application/vnd.slovik.parts+json'
  if (session) headers.Authorization = 'Bearer ' + session.token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (key) headers['Idempotency-Key'] = key
  const controller = new AbortController()
  let timer = setTimeout(() => controller.abort(), path === 'login' && !key ? 40000 : timeout)
  try {
    const url = await address(controller.signal)
    // A container may be scaled to zero. Avoid aborting the first cold
    // request before the image and the encrypted snapshot have loaded.
    if (!socket && new URL(url).hostname.endsWith('.containerapps.ru')) {
      const cold = Date.now() - lastResponse > 25000
      if (cold) {
        clearTimeout(timer)
        timer = setTimeout(() => controller.abort(), 35000)
      }
    }
    const r =
      socket && session
        ? await reconnect(retryURL, path, body, session.token, controller.signal)
        : await fetch(url + '/' + path, {
            method: body === undefined ? 'GET' : 'POST',
            body: body === undefined ? undefined : JSON.stringify(body),
            headers,
            credentials: 'omit',
            cache: 'no-store',
            redirect: 'error',
            signal: controller.signal,
          })
    const data = await r.json().catch(() => undefined)
    if (!r.ok || data === undefined) {
      if (r.status === 401 && session && (await get<Login>('login'))?.token === session.token)
        await clearSession()
      if (r.status >= 500 || (r.status === 410 && path === 'parts') || data === undefined)
        throw new Failure(0, 'Сервер временно недоступен')
      const message =
        typeof data?.detail === 'string'
          ? data.detail
          : (data?.errors?.[0]?.reason ?? 'Проверьте заполненные поля')
      throw new Failure(r.status, message, data)
    }
    lastResponse = Date.now()
    if (socket) reconnectUntil = Date.now() + 90000
    if (data?._parts && path !== 'parts') return (await assemble(data)) as T
    return data as T
  } catch (e) {
    if (e instanceof Failure) throw e
    throw new Failure(0, 'Не удалось связаться с сервером')
  } finally {
    clearTimeout(timer)
  }
}
export const post = <T = Record<string, unknown>>(path: string, body: unknown = {}, key?: string) =>
  request<T>(path, body, key)
export const message = (e: unknown) => (e instanceof Error ? e.message : 'Не удалось выполнить действие')
export const offline = (e: unknown) => e instanceof Failure && e.status === 0
export const uid = () => crypto.randomUUID()
export const nowDate = (tz = 'Europe/Moscow') =>
  new Intl.DateTimeFormat('sv-SE', { timeZone: tz }).format(new Date())
export function shiftDay(day: string, n: number) {
  const date = new Date(day + 'T12:00:00Z')
  date.setUTCDate(date.getUTCDate() + n)
  return date.toISOString().slice(0, 10)
}
let familyZone = 'Europe/Moscow'
export function setZone(tz: string) {
  familyZone = tz
}
export function dateTime(s?: string | null, day = true) {
  if (!s) return 'Пока нет'
  const d = new Date(s)
  return d.toLocaleString('ru-RU', {
    timeZone: familyZone,
    ...(day ? { day: 'numeric', month: 'short' } : {}),
    hour: '2-digit',
    minute: '2-digit',
  })
}
export function countText(n: number, one: string, few: string, many: string) {
  return (
    n +
    ' ' +
    (n % 100 >= 11 && n % 100 <= 14
      ? many
      : n % 10 === 1
        ? one
        : n % 10 >= 2 && n % 10 <= 4
          ? few
          : many)
  )
}
export const wordsText = (n: number) => countText(n, 'слово', 'слова', 'слов')
export const formNames: Record<string, string> = {
  word: 'Слово',
  v1: 'V1 · Начальная форма',
  v2: 'V2 · Past Simple',
  v3: 'V3 · Past Participle',
}
export const directionText: Record<string, string> = { en_ru: 'EN → RU', ru_en: 'RU → EN', written: '' }
export const results: Record<string, string> = {
  correct: 'Верно',
  wrong: 'Ошибка',
  dont_know: 'Не знаю',
  hint: 'Подсказка',
}
export function deviceLabel() {
  const u = navigator.userAgent
  return /iPhone/.test(u)
    ? 'iPhone'
    : /iPad/.test(u)
      ? 'iPad'
      : /Android/.test(u)
        ? 'Android'
        : /Macintosh/.test(u)
          ? 'Mac'
          : /Windows/.test(u)
            ? 'Windows'
            : 'Браузер'
}
