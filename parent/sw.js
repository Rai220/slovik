const VERSION = 'd2d1e519f61e'
const ROLE = 'parent'
const PREFIX = 'slovik-' + ROLE + '-'
const SHELL = new URL('./', self.registration.scope).href
const FILES = ["/slovik/parent/","/slovik/config.json","/slovik/parent/manifest.webmanifest","/slovik/parent/icon-192.png","/slovik/parent/icon-180.png","/slovik/parent/icon-512.png","/slovik/parent/maskable.png","/slovik/assets/parent-Crc5I7vY.js","/slovik/assets/parent-rlrFnOL1.css","/slovik/assets/word-D2bA4OlF.js","/slovik/assets/word--rX3clxx.css","/slovik/assets/mark-BQRW3EJx.svg","/slovik/assets/bird-BvHjp-OF.svg","/slovik/assets/nunito-cyrillic-wght-normal-CY6AOgYE.woff2","/slovik/assets/nunito-latin-wght-normal-BzFMHfZw.woff2"]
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
      let n = 1
      try {
        n = Number(event.data.json().badge) || 1
      } catch {}
      await Promise.all([
        self.registration.showNotification('Словик', {
          body: 'Пора немного позаниматься!',
          tag: 'slovik-daily',
          icon: './icon-192.png',
          badge: './icon-192.png',
        }),
        self.navigator.setAppBadge?.(Math.max(1, n))?.catch(() => {}),
      ])
    })(),
  )
})
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const existing = windows.find((c) => c.url.startsWith(SHELL))
      if (existing) {
        await existing.focus()
        existing.postMessage({ type: 'refresh' })
        return
      }
      await self.clients.openWindow(SHELL)
    })(),
  )
})
