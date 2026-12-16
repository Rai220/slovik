import { useEffect, useState } from 'react'
import { Download, RefreshCw } from 'lucide-react'

const release = document.querySelector<HTMLMetaElement>('meta[name="slovik-release"]')?.content
const recovery = location.pathname.endsWith('/update.html')
const enabled = Boolean(release && 'serviceWorker' in navigator)
const options = { scope: './', updateViaCache: 'none' } as const
let lastCheck = 0
let reloading = false
let inFlight: Promise<string> | undefined
const ready = 'slovik-update-ready'

function apply() {
  if (reloading) return
  reloading = true
  if (recovery) location.replace('./' + location.hash)
  else location.reload()
}

function offer(version: string) {
  if (!release || version === release || !/^[a-f0-9]{12}$/.test(version)) return
  // Only reload a resting screen. Do not lose an open invitation, entry form,
  // in-progress answer or an unconfirmed parental action.
  if (
    document.visibilityState === 'visible' &&
    document.querySelector('.parent-app, .child-app') &&
    !document.querySelector('form, dialog[open], input, textarea, [contenteditable], .spin, .study')
  )
    apply()
  else window.dispatchEvent(new Event(ready))
}

function activeVersion(worker: ServiceWorker) {
  return new Promise<string>((resolve, reject) => {
    const pipe = new MessageChannel()
    const timer = setTimeout(() => {
      pipe.port1.close()
      reject(Error('Worker did not confirm the release'))
    }, 5000)
    pipe.port1.onmessage = ({ data }) => {
      clearTimeout(timer)
      pipe.port1.close()
      if (data?.type === 'slovik-release' && /^[a-f0-9]{12}$/.test(data.version)) resolve(data.version)
      else reject(Error())
    }
    worker.postMessage({ type: 'slovik-version' }, [pipe.port2])
  })
}

async function install(force: boolean) {
  const manager = navigator.serviceWorker
  const scope = new URL('./', location.href).href
  const previous = await manager.getRegistration(scope)
  const own = previous?.scope === scope ? previous : undefined
  let next = release
  if (force) {
    // Older workers do not intercept this URL. A query also avoids stale CDN entries.
    const res = await fetch('./update.html?check=' + Date.now(), {
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(15000),
    })
    if (!res.ok) throw Error()
    const html = await res.text()
    next = html.match(/name="slovik-release" content="([a-f0-9]{12})"/)?.[1]
    if (!next) throw Error()
  }
  const register = !own || force || recovery
  const url = force || recovery ? './sw.js?release=' + next : './sw.js'
  const reg = register ? await manager.register(url, options) : await own.update()
  const worker = reg.installing || reg.waiting
  if (worker) {
    await new Promise<void>((resolve, reject) => {
      const stop = setTimeout(() => done(false), 55000)
      function done(ok: boolean) {
        clearTimeout(stop)
        worker?.removeEventListener('statechange', changed)
        if (ok) resolve()
        else reject(Error())
      }
      function changed() {
        if (worker?.state === 'activated') done(true)
        if (worker?.state === 'redundant') done(false)
      }
      worker.addEventListener('statechange', changed)
      changed()
    })
  }
  if (!reg.active) throw Error()
  const active = await activeVersion(reg.active)
  if (force && active !== next) return 'Обновление ещё загружается. Попробуйте чуть позже.'
  if (active !== release) {
    offer(active)
    return 'Обновление загружено'
  }
  return 'Установлена последняя версия'
}

export function checkUpdate(force = false): Promise<string> {
  if (!enabled) return Promise.resolve('Откройте приложение в обычном браузере')
  if (!navigator.onLine) return Promise.resolve('Для обновления нужен интернет')
  if (!force && Date.now() - lastCheck < 60000) return Promise.resolve('')
  if (inFlight) return force ? inFlight.then(() => checkUpdate(true)) : inFlight
  lastCheck = Date.now()
  inFlight = install(force)
    .catch(() => {
      lastCheck = 0
      return 'Сеть недоступна. Текущая версия сохранена.'
    })
    .finally(() => {
      inFlight = undefined
    })
  return inFlight
}

export function UpdateNotice() {
  const [available, setAvailable] = useState(false)
  useEffect(() => {
    if (!enabled) return
    const manager = navigator.serviceWorker
    const show = () => setAvailable(true)
    const visible = () => {
      if (document.visibilityState === 'visible') void checkUpdate()
    }
    const change = () => {
      if (manager.controller)
        void activeVersion(manager.controller)
          .then(offer)
          .catch(() => {})
    }
    const message = (event: MessageEvent) => {
      if (event.source === manager.controller && event.data?.type === 'slovik-release')
        offer(event.data.version)
    }
    window.addEventListener(ready, show)
    manager.addEventListener('controllerchange', change)
    manager.addEventListener('message', message)
    window.addEventListener('online', visible)
    document.addEventListener('visibilitychange', visible)
    const interval = setInterval(visible, 15 * 60 * 1000)
    void checkUpdate()
    return () => {
      window.removeEventListener(ready, show)
      manager.removeEventListener('controllerchange', change)
      manager.removeEventListener('message', message)
      window.removeEventListener('online', visible)
      document.removeEventListener('visibilitychange', visible)
      clearInterval(interval)
    }
  }, [])
  if (!available) return null
  return (
    <aside className="update-ready" role="status">
      <span>Новая версия готова</span>
      <button className="primary" onClick={apply}>
        <RefreshCw />
        Перезапустить
      </button>
    </aside>
  )
}

export function UpdateButton() {
  const [busy, checking] = useState(false)
  const [message, setMessage] = useState('')
  if (!release) return null
  async function check() {
    checking(true)
    setMessage('')
    try {
      setMessage(await checkUpdate(true))
    } finally {
      checking(false)
    }
  }
  return (
    <div className="update-box">
      <button type="button" className="subtle" disabled={busy} onClick={check}>
        <Download />
        {busy ? 'Проверяем…' : 'Проверить обновления'}
      </button>
      <small>Версия {release.slice(0, 7)}</small>
      {message && <small role="status">{message}</small>}
    </div>
  )
}
