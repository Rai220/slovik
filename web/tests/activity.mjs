import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import vm from 'node:vm'
import { chromium, webkit } from 'playwright'
const base = process.env.TEST_PAGE_ROOT,
  api = process.env.TEST_API
if (!base?.startsWith('http://127.0.0.1:') || !api?.startsWith('http://127.0.0.1:'))
  throw Error('Only the disposable server')
const key = (await readFile(process.env.TEST_KEY, 'utf8')).trim()
const call = async (path, body, token) => {
  const r = await fetch(api + path, {
    method: body ? 'POST' : 'GET',
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': crypto.randomUUID(),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
    },
    body: JSON.stringify(body),
  })
  assert.ok(r.ok, path + ' ' + r.status)
  return r.json()
}
const { token } = await call('login', { role: 'parent', code: key })
const other = await call('children', { name: 'Даня', reminder: '07:30' }, token)
const watcher = await call('children', { name: 'Взрослый', adult: true, reminder: '17:00' }, token)
await call(
  'words/batch',
  { child_ids: [other.id, watcher.id], items: [{ en: 'day', ru: 'день' }], dry_run: false },
  token,
)
const { code } = await call('children/' + watcher.id + '/code', {}, token)
const childCode = await call('children/' + other.id + '/code', {}, token)
const browser = await chromium.launch()
const wk = await webkit.launch()
const config = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, locale: 'ru-RU' }
const parent = await browser.newPage(config),
  student = await wk.newPage({ ...config, viewport: { width: 320, height: 650 } })
const context = await browser.newContext(config)
const phone = await context.newPage()
const errors = []
for (const p of [parent, phone, student]) {
  p.setDefaultTimeout(9000)
  p.on('pageerror', (e) => errors.push(e.message))
}
const btn = (page, name) => page.getByRole('button', { name, exact: true }).first()
async function sign(page, app, code) {
  await page.goto(base + app + '/')
  await page.locator('.auth-field input').fill(code)
  await btn(page, 'Войти').click()
  await page.locator(app === 'parent' ? '.parent-main' : '.child-main').waitFor()
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => true))
}
const shot = async (p, id) => {
  await p.evaluate(() => document.fonts.ready)
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true)
  await p.screenshot({ path: '../tmp/e2e-shots/notify-' + id + '.png', fullPage: true })
}
try {
  await sign(parent, 'parent', key)
  await btn(parent, 'Взрослый').click()
  await btn(parent, 'Настройки профиля Взрослый').click()
  const section = parent.locator('.monitor-selection')
  await btn(section, 'Даня').click()
  await section.scrollIntoViewIfNeeded()
  await shot(parent, 'grant')
  await btn(parent.locator('dialog'), 'Сохранить').click()
  await parent.locator('dialog').waitFor({ state: 'hidden' })
  await sign(phone, 'child', code)
  await phone.getByText('Пока нет ответов').waitFor()
  assert.equal(await phone.locator('.activity-person').count(), 1)
  await shot(phone, 'home')
  await phone.locator('.family-summary').click()
  const pref = phone.locator('.activity-preferences')
  assert.equal(await pref.locator('input[type=time]').inputValue(), '20:00')
  assert.equal(await pref.locator('input[type=checkbox]:checked').count(), 2)
  await pref.locator('input[type=time]').fill('21:45')
  await pref.getByText('Когда позанимались', { exact: false }).first().click()
  await btn(phone, 'Сохранить уведомления').click()
  await phone.getByText('Уведомления сохранены').waitFor()
  await phone.goto(base + 'child/?test#activity')
  await pref.waitFor()
  assert.equal(await pref.locator('input[type=time]').inputValue(), '21:45')
  assert.equal(await pref.locator('input[type=checkbox]:checked').count(), 1)
  await pref.locator('input[type=checkbox]').first().check()
  await btn(phone, 'Сохранить уведомления').click()
  await phone.getByText('Уведомления сохранены').waitFor()
  await sign(student, 'child', childCode.code)
  assert.equal(await student.locator('.family-summary').count(), 0)
  await btn(student, 'Начать').click()
  await btn(student, 'Попробовать').click()
  await student.locator('.answer-box input').fill('day')
  await btn(student, 'Проверить').click()
  await student.locator('.feedback').waitFor()
  await btn(student, 'Итоги').click()
  await student.locator('.summary .summary-word small').first().waitFor()
  await btn(phone, 'Главная').click()
  await phone
    .locator('.activity-person')
    .getByText(/Первый ответ в/)
    .waitFor()
  await shot(phone, 'done')
  await phone.evaluate(() =>
    navigator.serviceWorker.dispatchEvent(
      new MessageEvent('message', { data: { type: 'show-family' } }),
    ),
  )
  await pref.waitFor()
  await phone.getByText(/Личное напоминание в 17:00/).waitFor()
  await shot(phone, 'settings')
  for (const width of [320, 412]) {
    await phone.setViewportSize({ width, height: 780 })
    await shot(phone, 'settings-' + width)
  }
  const persisted = await phone.evaluate(
    () =>
      new Promise((resolve, reject) => {
        const open = indexedDB.open(
          'slovik-v1-' +
            (new URL('../', location.href).pathname === '/slovik/'
              ? ''
              : new URL('../', location.href).pathname + ':') +
            'child',
        )
        open.onerror = () => reject()
        open.onsuccess = () => {
          const r = open.result.transaction('state').objectStore('state').getAll()
          r.onsuccess = () => resolve(JSON.stringify(r.result))
        }
      }),
  )
  assert.ok(!persisted.includes('Даня') && !persisted.includes('first_at'))
  await btn(parent, 'Настройки профиля Взрослый').click()
  assert.equal(await btn(section, 'Даня').getAttribute('aria-pressed'), 'true')
  await btn(section, 'Даня').click()
  await btn(parent.locator('dialog'), 'Сохранить').click()
  await parent.locator('dialog').waitFor({ state: 'hidden' })
  await btn(phone, 'Обновить').click()
  await pref.waitFor({ state: 'hidden' })
  assert.deepEqual(errors, [])
  console.log(
    'PASS family grant from parent phone, daily status, saved preferences, click target, privacy, unshare',
  )
} catch (e) {
  await shot(phone, 'fail')
  throw e
} finally {
  await wk.close()
  await browser.close()
}

const worker = await readFile(process.env.SLOVIK_DIST + '/child/sw.js', 'utf8')
const listeners = {},
  actions = [],
  visits = [],
  messages = []
const self = {
  registration: {
    scope: base + 'child/',
    showNotification: async (title, options) => actions.push({ title, ...options }),
  },
  navigator: {
    setAppBadge: async () => {
      throw Error('Unexpected change to personal counter')
    },
  },
  clients: { matchAll: async () => [], openWindow: async (url) => visits.push(url) },
  addEventListener: (name, cb) => {
    listeners[name] = cb
  },
}
vm.runInNewContext(worker, { self, URL })
let wait
for (const kind of ['studied', 'missing', 'test']) {
  listeners.push({
    data: { json: () => ({ kind, title: 'secret', body: 'secret', badge: 53 }) },
    waitUntil: (p) => {
      wait = p
    },
  })
  await wait
}
assert.equal(actions.length, 3)
assert.notEqual(actions[0].body, actions[1].body)
assert.notEqual(actions[0].tag, actions[1].tag)
assert.notEqual(actions[1].tag, 'slovik-daily')
assert.equal(actions[2].tag, 'slovik-test')
assert.ok(!JSON.stringify(actions).includes('secret'))
listeners.notificationclick({
  notification: { ...actions[0], close() {} },
  waitUntil: (p) => {
    wait = p
  },
})
await wait
assert.deepEqual(visits, [base + 'child/#activity'])
self.clients.matchAll = async () => [
  { url: base + 'child/', focus: async () => {}, postMessage: (d) => messages.push(d.type) },
]
listeners.notificationclick({
  notification: { ...actions[1], close() {} },
  waitUntil: (p) => {
    wait = p
  },
})
await wait
assert.deepEqual(messages, ['show-family'])
console.log(
  'PASS incoming family pushes separated from personal reminder and badge, privacy and click routing',
)
