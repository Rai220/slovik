/** A pre-release site served from a legacy worker must upgrade without an explicit tab reload. */
import assert from 'node:assert/strict'
import { readFile, writeFile, rm } from 'node:fs/promises'
import { resolve, sep } from 'node:path'
import { chromium, webkit } from 'playwright'

const base = process.env.TEST_PAGE_ROOT
const dir = resolve(process.env.SLOVIK_DIST || '.')
if (!base?.startsWith('http://127.0.0.1:') || !dir.startsWith(resolve('../tmp') + sep))
  throw Error('Disposable localhost build only')
const root = new URL(base).pathname
const cfg = JSON.parse(await readFile(dir + '/config.json', 'utf8'))
const roles = ['child', 'parent']
const helper = dir + '/upgrade-test.html'
const files = [helper]
await writeFile(helper, '<!doctype html><title>Test</title>', { flag: 'wx' })
try {
  for (const role of roles) {
    const prefix = 'slovik-' + (root === '/slovik/' ? '' : root + ':') + role + '-'
    const home = root + role + '/'
    const legacy =
      '<!doctype html><title>Old app</title><script>sessionStorage.setItem("old-app",location.pathname);navigator.serviceWorker.register("./sw.js",{scope:"./",updateViaCache:"none"})</script>'
    const config = role === 'child' ? { api: 'https://retired.invalid/api/v1' } : cfg
    const script = [
      'const home=' + JSON.stringify(home),
      'const cache=' + JSON.stringify(prefix + 'legacy'),
      'self.oninstall = event => event.waitUntil((async () => {',
      ' const store = await caches.open(cache)',
      ' await store.put(home, new Response(' +
        JSON.stringify(legacy) +
        ', { headers: {"Content-Type": "text/html"} }))',
      ' await store.put(' +
        JSON.stringify(root + 'config.json') +
        ',new Response(' +
        JSON.stringify(JSON.stringify(config)) +
        '))',
      ' await self.skipWaiting()',
      '})())',
      'self.onactivate = event => event.waitUntil(self.clients.claim())',
      'self.onfetch = event => { if(new URL(event.request.url).pathname===home) event.respondWith(caches.match(home)) }',
    ].join('\n')
    const file = dir + '/' + role + '/upgrade-legacy.js'
    await writeFile(file, script, { flag: 'wx' })
    files.push(file)
  }
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch({ headless: true })
    try {
      for (const direct of [false, true]) {
        const context = await browser.newContext({
          viewport: { width: 375, height: 812 },
          isMobile: true,
          hasTouch: true,
          locale: 'ru-RU',
        })
        const p = await context.newPage()
        p.setDefaultTimeout(15000)
        const errors = []
        p.on('pageerror', (e) => errors.push(e.message))
        for (const role of roles) {
          await p.goto(base + 'upgrade-test.html')
          await p.evaluate(
            async ({ role, root }) => {
              // A sentinel in the real per-role store must survive both update paths.
              await new Promise((ok, fail) => {
                const db = indexedDB.open(
                  'slovik-v1-' + (root === '/slovik/' ? '' : root + ':') + role,
                  1,
                )
                db.onupgradeneeded = () => db.result.createObjectStore('state')
                db.onerror = () => fail(db.error)
                db.onsuccess = () => {
                  const tx = db.result.transaction('state', 'readwrite')
                  tx.objectStore('state').put(role, 'witness')
                  tx.oncomplete = () => {
                    db.result.close()
                    ok()
                  }
                }
              })
              const reg = await navigator.serviceWorker.register('./' + role + '/upgrade-legacy.js', {
                scope: './' + role + '/',
              })
              const worker = reg.installing || reg.waiting || reg.active
              await new Promise((ok, fail) => {
                function step() {
                  if (worker.state === 'activated') ok()
                  if (worker.state === 'redundant') fail(Error('Invalid fixture'))
                }
                worker.onstatechange = step
                step()
              })
            },
            { role, root },
          )
          const start = base + role + '/'
          const html = await readFile(dir + '/' + role + '/index.html', 'utf8')
          const version = html.match(/name="slovik-release" content="([a-f0-9]{12})"/)[1]
          assert.equal(await readFile(dir + '/' + role + '/update.html', 'utf8'), html)
          await p.goto(start + (direct ? 'update.html' : ''), { waitUntil: 'commit' })
          await p.getByText('Версия ' + version.slice(0, 7)).waitFor()
          if (!direct)
            assert.equal(
              await p.evaluate(() => sessionStorage.getItem('old-app')),
              new URL(start).pathname,
            )
          await p
            .getByRole('heading', {
              name: role === 'parent' ? 'Вход для родителя' : 'Привет!',
              exact: true,
            })
            .waitFor()
          await p.getByRole('button', { name: 'Проверить обновления' }).click()
          await p.getByText('Установлена последняя версия').waitFor()
          assert.equal(await p.locator('meta[name=slovik-api]').getAttribute('content'), cfg.api)
          assert.deepEqual(
            await p.evaluate(async () => await (await fetch('../config.json')).json()),
            cfg,
          )
        }
        await context.setOffline(true)
        for (const role of roles) {
          await p.goto(base + role + '/', { waitUntil: 'domcontentloaded' })
          await p.getByRole('button', { name: 'Проверить обновления' }).click()
          await p.getByText('Для обновления нужен интернет').waitFor()
          const value = await p.evaluate(
            ({ role, root }) =>
              new Promise((ok, fail) => {
                const db = indexedDB.open(
                  'slovik-v1-' + (root === '/slovik/' ? '' : root + ':') + role,
                  1,
                )
                db.onsuccess = () => {
                  const r = db.result.transaction('state').objectStore('state').get('witness')
                  r.onsuccess = () => {
                    db.result.close()
                    ok(r.result)
                  }
                  r.onerror = () => fail(r.error)
                }
              }),
            { role, root },
          )
          assert.equal(value, role)
        }
        assert.deepEqual(errors, [])
        console.log(
          'PASS',
          engine.name(),
          direct ? 'update.html' : 'automatic upgrade',
          'old and current host, both scopes, preserved local data and offline restart',
        )
        await context.close()
      }
    } finally {
      await browser.close()
    }
  }
} finally {
  await Promise.all(files.map((file) => rm(file, { force: true })))
}
