const VERSION = '354bc2a92fdc'
const ROLE = 'child'
const PROJECT = new URL('../', self.registration.scope).pathname
const PREFIX = 'slovik-' + (PROJECT === '/slovik/' ? '' : PROJECT + ':') + ROLE + '-'
const SHELL = new URL('./', self.registration.scope).href
const INTEGRITY = {"/slovik/child/":"sha256-/ke2xmo6v7HcxXN/hTekHcxIpOftS/LkMnI8bSYzquQ=","/slovik/config.json":"sha256-gcB8KOAsU7Wt2s03Dvjt73FHTJ+vvAFYyqiP5tcVBCI=","/slovik/child/manifest.webmanifest":"sha256-KqyrpWyza5PoNwCEWreOg77m/7RIVel1FWxKx4rfXsw=","/slovik/child/icon-192.png":"sha256-7Ysatm6q2qOJ99yFxLi1uqhZeolJRmDET4gH11qioo4=","/slovik/child/icon-180.png":"sha256-ABQT9SoZKsb+wd8Zdy/JyXv2LiZAst3+NlPLVYT3M3g=","/slovik/child/icon-512.png":"sha256-9QQSyDgwVM0TbRWjwwvqrQd52QoSPQ7CrGq9hPzYMjU=","/slovik/child/maskable.png":"sha256-9A875bkQOhS7EVer6r/LkY7E/s8+WIOxWhgfmg0tUbM=","/slovik/assets/child-BKZ0TM0U.js":"sha256-NTsgM94sntoNbadIFhDE+xB/RU1Z5IxJkvnSAxcYoPE=","/slovik/assets/child-9ZgnRcco.css":"sha256-bpKQxul4Mr+jOKQt8Sf4mZlNScEjXt8PRczFt7EXoMo=","/slovik/assets/word-BSFpw6Ni.js":"sha256-KeZdLDtgfS0irYau65I3ewqhBQbYSsBvCX7asIPbn7I=","/slovik/assets/word-BKRQ96_z.css":"sha256-BlXAQ8evbAlIZau3Pz6K8OTHapOZNfHSY+0fIEsbJaQ=","/slovik/assets/mark-BQRW3EJx.svg":"sha256-wMU/oLqUZXLSUpfqk5Rzn6wNqeQVN2f7+lPjBAYlQPw=","/slovik/assets/bird-BvHjp-OF.svg":"sha256-J0BzDURJLEtY7RBOCao3TFN3/4sszo1gKGLCbQ0SI7Y=","/slovik/assets/nunito-cyrillic-wght-normal-CY6AOgYE.woff2":"sha256-Y7FOPvCWZ4VDi4lHOA37ytF4y9PGpe0hcmcsoNi4Oaw=","/slovik/assets/nunito-latin-wght-normal-BzFMHfZw.woff2":"sha256-ujREUeqyWyF6FlNjsZggSKXlgwoNrzZXeXOVWgTKx5M="}
const FILES = Object.keys(INTEGRITY)

// The site may change while the worker is installing. Only activate a complete
// set of matching files. Keep successful downloads when another file times out.
async function download(cache, path) {
  if (await cache.match(path)) return
  for (let attempt = 0; attempt < 3; attempt++) {
    const controller = new AbortController()
    const limit = setTimeout(() => controller.abort(), 10000)
    try {
      const response = await fetch(path, {
        cache: !attempt && path.includes('/assets/') ? 'force-cache' : 'reload',
        credentials: 'omit',
        integrity: INTEGRITY[path],
        redirect: 'error',
        signal: controller.signal,
      })
      if (!response.ok) throw Error('Resource unavailable')
      await cache.put(path, response)
      return
    } catch (error) {
      if (attempt === 2) throw error
    } finally {
      clearTimeout(limit)
    }
  }
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(PREFIX + VERSION)
      await Promise.all(FILES.map((path) => download(cache, path)))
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
      // The manifest hash covers both HTML and config. Install a new version
      // atomically instead of making a slow network the gate to every launch.
      return local || fetch(req, { cache: 'no-cache' })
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
