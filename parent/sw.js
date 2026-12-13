const VERSION = '86b10e603223'
const ROLE = 'parent'
const PROJECT = new URL('../', self.registration.scope).pathname
const PREFIX = 'slovik-' + (PROJECT === '/slovik/' ? '' : PROJECT + ':') + ROLE + '-'
const SHELL = new URL('./', self.registration.scope).href
const FILES = ["/slovik/parent/","/slovik/config.json","/slovik/parent/manifest.webmanifest","/slovik/parent/icon-192.png","/slovik/parent/icon-180.png","/slovik/parent/icon-512.png","/slovik/parent/maskable.png","/slovik/assets/parent-DIij3KI1.js","/slovik/assets/parent-s2IRiwbY.css","/slovik/assets/word-CHm3eS65.js","/slovik/assets/word-BKRQ96_z.css","/slovik/assets/mark-BQRW3EJx.svg","/slovik/assets/bird-BvHjp-OF.svg","/slovik/assets/nunito-cyrillic-wght-normal-CY6AOgYE.woff2","/slovik/assets/nunito-latin-wght-normal-BzFMHfZw.woff2"]
self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(PREFIX + VERSION)
      await cache.addAll(FILES.map((u) => new Request(u, { cache: 'reload' })))
      await self.skipWaiting()
    })(),
  )
})
self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      for (const key of await caches.keys()) {
        if (key.startsWith(PREFIX) && key !== PREFIX + VERSION) await caches.delete(key)
      }
      await self.clients.claim()
    })(),
  )
})
self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return
  const url = new URL(req.url)
  const isPage =
    req.mode === 'navigate' &&
    (url.pathname === new URL(SHELL).pathname || url.pathname === new URL(SHELL + 'index.html').pathname)
  if (!isPage && !FILES.includes(url.pathname)) return
  event.respondWith(
    (async () => {
      const cache = await caches.open(PREFIX + VERSION)
      const local = await cache.match(isPage ? SHELL : url.pathname)
      if (!isPage && !url.pathname.endsWith('/config.json') && local) return local
      try {
        const response = await fetch(req, { cache: 'no-cache' })
        return response.ok || !local ? response : local
      } catch (error) {
        if (local) return local
        throw error
      }
    })(),
  )
})
self.addEventListener('push', (event) => {
  if (ROLE !== 'child') return
  event.waitUntil(
    (async () => {
      let payload = {}
      try {
        payload = event.data.json() || {}
      } catch {}
      // Do not display server-provided text, names or scores on a locked phone.
      const common = { icon: './icon-192.png', badge: './icon-192.png' }
      if (payload.kind === 'studied' || payload.kind === 'missing') {
        const missing = payload.kind === 'missing'
        return self.registration.showNotification('Словик · Семья', {
          ...common,
          body: missing
            ? 'Сегодня ещё не все занимались. Проверьте, кому напомнить.'
            : 'Кто-то из семьи уже позанимался. Нажмите, чтобы узнать, кто и когда.',
          ...(missing ? { tag: 'slovik-family-missing' } : {}),
          data: { section: 'activity' },
        })
      }
      if (payload.kind === 'test') {
        return self.registration.showNotification('Словик', {
          ...common,
          body: 'Проверка связи. Уведомления работают!',
          tag: 'slovik-test',
        })
      }
      const n = Number(payload.badge) || 1
      await Promise.all([
        self.registration.showNotification('Словик', {
          ...common,
          body: 'Пора немного позаниматься!',
          tag: 'slovik-daily',
        }),
        self.navigator.setAppBadge?.(Math.max(1, n))?.catch(() => {}),
      ])
    })(),
  )
})
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const family = event.notification.data?.section === 'activity'
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const existing = windows.find((c) => c.url.startsWith(SHELL))
      if (existing) {
        await existing.focus()
        existing.postMessage({ type: family ? 'show-family' : 'refresh' })
        return
      }
      await self.clients.openWindow(family ? SHELL + '#activity' : SHELL)
    })(),
  )
})
