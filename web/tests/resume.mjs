import { chromium } from 'playwright'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
import vm from 'node:vm'
const base = process.env.TEST_PAGE_ROOT
const api = process.env.TEST_API
if (!base?.startsWith('http://127.0.0.1:') || !api?.startsWith('http://127.0.0.1:'))
  throw Error('Local test only')
const pass = await readFile(process.env.TEST_KEY, 'utf8')
const call = async (path, data, token) => {
  const r = await fetch(api + path, {
    method: data ? 'POST' : 'GET',
    body: JSON.stringify(data),
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': crypto.randomUUID(),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
    },
  })
  assert.ok(r.ok, path + ' ' + r.status)
  return r.json()
}
const { token } = await call('login', { role: 'parent', code: pass })
const { id } = await call('children', { name: 'Вера' }, token)
const { code } = await call('children/' + id + '/code', {}, token)
await call(
  'words/batch',
  {
    child_ids: [id],
    dry_run: false,
    items: [
      { en: 'window', ru: 'окно' },
      { en: 'door', ru: 'дверь' },
    ],
  },
  token,
)
const b = await chromium.launch()
const ctx = await b.newContext({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true })
let page = await ctx.newPage()
const btn = (name) => page.getByRole('button', { name, exact: true }).first().click({ timeout: 8000 })
const ask = () => page.locator('.answer-box input')
const report = () => call('stats?child_id=' + id, undefined, token)
try {
  await page.goto(base + 'child/')
  await page.locator('input').fill(code)
  await btn('Войти')
  await page.getByText('Привет, Вера!').waitFor()
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => true))
  await page.context().clearPermissions()
  await btn('Настройки')
  await page.getByRole('heading', { name: 'Напоминания' }).waitFor()
  await btn('Главная')
  await btn('Начать')
  await btn('Попробовать')
  await btn('Попробовать')
  await ask().waitFor()
  const answer = (await page.locator('.ask-head h1').innerText()) === 'окно' ? 'window' : 'door'
  await ask().fill(answer)
  await page.reload()
  await btn('Продолжить')
  await ask().waitFor()
  await page.waitForFunction((a) => document.querySelector('.answer-box input')?.value === a, answer)
  let finish
  const recorded = new Promise((resolve) => {
    finish = resolve
  })
  await page.route('**/api/v1/practice/sync', async (route) => {
    if (route.request().method() !== 'POST') {
      return route.continue()
    }
    const r = await route.fetch()
    finish(r.ok())
    await route.abort('failed')
  })
  await btn('Проверить')
  await page.getByText('Правильно!').waitFor()
  await btn('К началу')
  assert.ok(
    await Promise.race([recorded, new Promise((resolve) => setTimeout(() => resolve(false), 7000))]),
  )
  assert.equal((await report()).attempts, 1)
  await ctx.setOffline(true)
  await page.close()
  page = await ctx.newPage()
  await page.goto(base + 'child/')
  await page.getByText('Привет, Вера!').waitFor()
  await btn('Продолжить')
  await page.getByText('Правильно!').waitFor({ timeout: 5000 })
  await btn('Дальше')
  await ask().waitFor({ timeout: 6000 })
  const second = (await page.locator('.ask-head h1').innerText()) === 'окно' ? 'window' : 'door'
  assert.notEqual(second, answer)
  await ask().fill(second)
  await btn('Проверить')
  await page.getByText('Правильно!').waitFor()
  await btn('Итоги')
  await page.locator('.summary').waitFor()
  await btn('На главную')
  await btn('Добавить слово')
  await page.getByPlaceholder('Например, wheel').fill('board')
  await page.getByPlaceholder('колесо').fill('доска')
  await btn('Сохранить')
  await page.getByText(/Сохранено на телефоне/).waitFor()
  await btn('Понятно')
  await ctx.setOffline(false)
  await page.getByText('Сохранённые данные отправлены.').waitFor({ timeout: 12000 })
  await btn('Понятно')
  const r = await report()
  assert.deepEqual([r.attempts, r.checked, r.counts.correct, r.dictionary], [2, 2, 2, 3])
  const cached = await page.evaluate(async () => {
    const urls = []
    for (const k of await caches.keys()) {
      for (const r of await (await caches.open(k)).keys()) urls.push(r.url)
    }
    return urls
  })
  assert.ok(
    cached.length > 0 && cached.every((url) => !url.includes('/api/') && !url.includes('/parent/')),
  )
  await call(
    'devices/' +
      (await call('devices', undefined, token)).devices.find((d) => d.child_id === id).id +
      '/revoke',
    {},
    token,
  )
  await btn('Обновить')
  await page.locator('.auth-field').waitFor({ timeout: 9000 })
  assert.equal(
    await page
      .locator('body')
      .innerText()
      .then((t) => t.includes('Вера')),
    false,
  )
  const keys = await page.evaluate(
    async () =>
      await new Promise((ok, fail) => {
        const r = indexedDB.open(
          'slovik-v1-' +
            (new URL('../', location.href).pathname === '/slovik/'
              ? ''
              : new URL('../', location.href).pathname + ':') +
            'child',
        )
        r.onerror = () => fail()
        r.onsuccess = () => {
          const req = r.result.transaction('state').objectStore('state').getAllKeys()
          req.onsuccess = () => ok(req.result)
        }
      }),
  )
  assert.deepEqual(keys, [])
  console.log(
    'PASS entered text survives reload, lost acknowledgement, complete offline reopen, second offline answer and word, exact replay, revoked IDB cleared',
  )
} catch (e) {
  await page.screenshot({ path: '../tmp/resume-error.png' })
  throw e
} finally {
  await b.close()
}
const worker = await readFile(process.env.SLOVIK_DIST + '/child/sw.js', 'utf8')
const listeners = {},
  actions = []
const self = {
  registration: { scope: base + 'child/', showNotification: async (...a) => actions.push(a) },
  navigator: { setAppBadge: async (n) => actions.push(n) },
  addEventListener: (t, fn) => (listeners[t] = fn),
}
vm.runInNewContext(worker, { self, URL })
let wait
listeners.push({
  data: { json: () => ({ badge: 7, extra: 'secret' }) },
  waitUntil: (p) => {
    wait = p
  },
})
await wait
assert.equal(actions[0][0], 'Словик')
assert.equal(actions[0][1].body, 'Пора немного позаниматься!')
assert.equal(actions[1], 7)
assert.ok(!JSON.stringify(actions).includes('secret'))
console.log('PASS service worker simulated notification and badge without personal content')

// Reproduce an interrupted Pages publication. Only the failed resource should
// be requested again. An incomplete worker must never take over the old app.
async function install(failures) {
  const events = {},
    saved = new Map(),
    attempts = new Map()
  let activated = false,
    target,
    completion
  const cache = { match: async (k) => saved.get(k), put: async (k, v) => saved.set(k, v) }
  vm.runInNewContext(worker, {
    self: {
      registration: { scope: base + 'child/' },
      addEventListener: (name, cb) => {
        events[name] = cb
      },
      skipWaiting: async () => {
        activated = true
      },
    },
    URL,
    AbortController,
    setTimeout,
    clearTimeout,
    Response,
    caches: { open: async () => cache, keys: async () => [] },
    fetch: async (url, init) => {
      assert.match(init.integrity, /^sha256-[A-Za-z0-9+/]{43}=$/)
      assert.ok(!url.includes('/api/'))
      url = url.split('?')[0]
      target ??= url
      const n = (attempts.get(url) || 0) + 1
      attempts.set(url, n)
      if (url === target && n <= failures) throw Error('bad file')
      return { ok: true }
    },
  })
  events.install({
    waitUntil: (p) => {
      completion = p
    },
  })
  if (failures >= 3) await assert.rejects(completion, /bad file/)
  else await completion
  assert.equal(activated, failures < 3)
  assert.ok(saved.size > 5)
  assert.equal(attempts.get(target), Math.min(failures + 1, 3))
  for (const [url, n] of attempts) if (url !== target) assert.equal(n, 1)
}
await install(1)
await install(3)
console.log('PASS retry one shell file, keep old worker on persistent failure')
