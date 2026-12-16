const VERSION = '466eb518b598'
const ROLE = 'parent'
const PROJECT = new URL('../', self.registration.scope).pathname
const PREFIX = 'slovik-' + (PROJECT === '/slovik/' ? '' : PROJECT + ':') + ROLE + '-'
const SHELL = new URL('./', self.registration.scope).href
const HOME = new URL(SHELL).pathname
const INTEGRITY = {"/slovik/parent/":"sha256-E4WPrn1jQoi8DW1Q1zNnqGJYm5eMGQ3ipDClhyMxUEY=","/slovik/config.json":"sha256-ggmAsgLM8SDp23YdY23mFNaYcNWEQKbJ5MMS1K/6YaU=","/slovik/parent/manifest.webmanifest":"sha256-cry/g3m1oBTW3YPth6qmKTPV+23QnKFnECY/1aCa2hg=","/slovik/parent/icon-192.png":"sha256-wTtUn1PCGp6K5fTKYdV0fBq5afDHo9+FYLrPzJYq6/o=","/slovik/parent/icon-180.png":"sha256-q+soVEKRX6YFwjPlUSd/9sS/eKpJOLyFF3zizdZK51A=","/slovik/parent/icon-512.png":"sha256-kgjJvDJCkuQMSAUz4yStY0LTkN5nj8fyFlmeO1wbdGI=","/slovik/parent/maskable.png":"sha256-jWFCnoQg3ZnHn4Br+OtPC1un9HbPN+nrnCgGYt/8w0I=","/slovik/assets/parent-CXsDhImK.js":"sha256-johGmdu5dCw6SzSlCr/WaB0owCDTuufqDRJxBvtyV+U=","/slovik/assets/parent-s2IRiwbY.css":"sha256-xYHlE6OCiYoIB1itYkP6bnYzNAz23473ZDCCRbivQTE=","/slovik/assets/word-CD0YBHEs.js":"sha256-nVKvJnk8vqnX41g3NFLGTkuBC10g9XSvUCWOCKIc5QY=","/slovik/assets/word-CA92NMaf.css":"sha256-fryq5riH4lTIz/oel5fJIVsTsc22oD4MXA5r3uf7ocI=","/slovik/assets/mark-BQRW3EJx.svg":"sha256-wMU/oLqUZXLSUpfqk5Rzn6wNqeQVN2f7+lPjBAYlQPw=","/slovik/assets/bird-BvHjp-OF.svg":"sha256-J0BzDURJLEtY7RBOCao3TFN3/4sszo1gKGLCbQ0SI7Y=","/slovik/assets/nunito-cyrillic-wght-normal-CY6AOgYE.woff2":"sha256-Y7FOPvCWZ4VDi4lHOA37ytF4y9PGpe0hcmcsoNi4Oaw=","/slovik/assets/nunito-latin-wght-normal-BzFMHfZw.woff2":"sha256-ujREUeqyWyF6FlNjsZggSKXlgwoNrzZXeXOVWgTKx5M="}
const DOCUMENT = "<!doctype html>\n<html lang=\"ru\"><head><meta name=\"slovik-release\" content=\"466eb518b598\"><meta name=\"slovik-api\" content=\"https://slovik.containerapps.ru/api/v1\" data-channel=\"true\"><link rel=\"preconnect\" href=\"https://slovik.containerapps.ru\" crossorigin><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self'; connect-src 'self' https://slovik.containerapps.ru wss://slovik.containerapps.ru; img-src 'self' data:; font-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; worker-src 'self'\">\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content\">\n<meta name=\"theme-color\" content=\"#f8f9ff\">\n<meta name=\"apple-mobile-web-app-capable\" content=\"yes\">\n<meta name=\"apple-mobile-web-app-title\" content=\"Словик · Родитель\">\n<meta name=\"apple-mobile-web-app-status-bar-style\" content=\"default\">\n<meta name=\"referrer\" content=\"no-referrer\">\n<meta name=\"robots\" content=\"noindex, nofollow\">\n<link rel=\"manifest\" href=\"./manifest.webmanifest\">\n<link rel=\"apple-touch-icon\" href=\"./icon-180.png\">\n<link rel=\"icon\" type=\"image/png\" href=\"./icon-192.png\">\n<title>Словик · Родитель</title>\n  <script type=\"module\" crossorigin src=\"/slovik/assets/parent-CXsDhImK.js\"></script>\n  <link rel=\"modulepreload\" crossorigin href=\"/slovik/assets/word-CD0YBHEs.js\">\n  <link rel=\"stylesheet\" crossorigin href=\"/slovik/assets/word-CA92NMaf.css\">\n  <link rel=\"stylesheet\" crossorigin href=\"/slovik/assets/parent-s2IRiwbY.css\">\n</head>\n<body><div id=\"root\"><noscript>Включите JavaScript, чтобы открыть приложение.</noscript></div></body>\n</html>"
const CONFIG = {"api":"https://slovik.containerapps.ru/api/v1","channel":true}
const FILES = Object.keys(INTEGRITY)
const CURRENT = PREFIX + VERSION

// Persistent URLs (icons in particular) can change between builds. Only reuse
// bytes from this project's own caches after verifying the new SHA-256.
async function reuse(cache, path, previous) {
  for (const old of previous) {
    try {
      const match = await old.match(path)
      if (!match?.ok) continue
      const hash = await crypto.subtle.digest('SHA-256', await match.clone().arrayBuffer())
      const digest = btoa(String.fromCharCode(...new Uint8Array(hash)))
      if ('sha256-' + digest !== INTEGRITY[path]) continue
      await cache.put(path, match)
      return true
    } catch {
      // An evicted or unreadable cache entry is a normal network miss.
    }
  }
  return false
}

async function download(cache, path, previous) {
  // Avoid a second round trip for mutable URLs: the document, configuration
  // and integrity map were published as a single service worker script.
  if (path === HOME || path === PROJECT + 'config.json') {
    const html = path === HOME
    return cache.put(
      path,
      new Response(html ? DOCUMENT : JSON.stringify(CONFIG), {
        headers: {
          'Content-Type': (html ? 'text/html' : 'application/json') + '; charset=utf-8',
          'Cache-Control': 'no-store',
        },
      }),
    )
  }
  if (await reuse(cache, path, [cache, ...previous])) return
  for (let attempt = 0; attempt < 3; attempt++) {
    const controller = new AbortController()
    const limit = setTimeout(() => controller.abort(), 12000)
    try {
      const url = attempt ? path + '?release=' + VERSION + '-' + attempt : path
      const response = await fetch(url, {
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

async function previousKeys() {
  return (await caches.keys()).filter((name) => name.startsWith(PREFIX) && name !== CURRENT)
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CURRENT)
      const previous = await Promise.all((await previousKeys()).map((key) => caches.open(key)))
      const todo = [...FILES]
      async function load() {
        while (todo.length) await download(cache, todo.shift(), previous)
      }
      await Promise.all(Array.from({ length: 4 }, load))
      await self.skipWaiting()
    })(),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keys = await previousKeys()
      let migrated = false
      for (const key of keys) {
        try {
          const old = await caches.open(key)
          const settings = await old.match(PROJECT + 'config.json')
          const page = await old.match(HOME)
          if (
            settings &&
            page &&
            (await settings.json()).api !== CONFIG.api &&
            !(await page.text()).includes('name="slovik-release"')
          )
            migrated = true
        } catch {
          /* A partial installation never owns the current cache. */
        }
      }
      await self.clients.claim()
      const windows = await self.clients.matchAll({ type: 'window' })
      for (const client of windows) {
        const url = new URL(client.url)
        if (url.origin !== new URL(SHELL).origin || ![HOME, HOME + 'index.html'].includes(url.pathname))
          continue
        if (migrated && !url.hash.startsWith('#join=') && typeof client.navigate === 'function') {
          // Clients predating the release listener keep the retired API in memory
          // and in the document CSP. Navigate once only on endpoint migration.
          // Awaiting this navigation would block the activating worker's own fetch.
          client.navigate(client.url).catch(() => {})
        } else {
          client.postMessage({ type: 'slovik-release', version: VERSION })
        }
      }
      for (const key of keys) await caches.delete(key)
    })(),
  )
})
self.addEventListener('message', (event) => {
  if (event.data?.type === 'slovik-version') {
    event.ports[0]?.postMessage({ type: 'slovik-release', version: VERSION })
  }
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
