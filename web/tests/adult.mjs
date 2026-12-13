import { chromium, webkit } from 'playwright'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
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
const { id } = await call('children', { name: 'Марина', daily: 3, lesson_size: 3 }, token)
const samples = [
  { en: 'capital', ru: 'столица' },
  { en: 'beautiful', ru: 'красивый' },
  { en: 'like', ru: 'нравиться' },
]
await call(
  'words/batch',
  { child_ids: [id], dry_run: false, set_name: 'Lesson 3', items: samples },
  token,
)
const b = await chromium.launch()
const wk = await webkit.launch()
const phone = await b.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })
const learner = await wk.newPage({
  viewport: { width: 375, height: 790 },
  hasTouch: true,
  isMobile: true,
})
const errors = []
for (const page of [phone, learner]) {
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(9000)
}
const shot = async (p, n) => {
  await p.evaluate(() => document.fonts.ready)
  await p.screenshot({ path: '../tmp/e2e-shots/adult-' + n + '.png', mask: [p.locator('.pair strong')] })
}
const btn = (p, name) => p.getByRole('button', { name, exact: true }).first()
async function sign(p, role, value) {
  await p.goto(base + role + '/')
  await p.locator('.auth-field input').fill(value.trim())
  await btn(p, 'Войти').click()
}
try {
  await sign(phone, 'parent', pass)
  await btn(phone, 'Марина').click()
  await btn(phone, 'Настройки профиля Марина').click()
  assert.equal(await btn(phone, 'Детский режим').getAttribute('aria-pressed'), 'true')
  await btn(phone, 'Взрослый режим').click()
  assert.equal(await btn(phone, 'Взрослый режим').getAttribute('aria-pressed'), 'true')
  await shot(phone, 'mode')
  await btn(phone, 'Сохранить').click()
  await phone
    .getByText(/Самопроверка · /)
    .first()
    .waitFor()
  const { code } = await call('children/' + id + '/code', {}, token)
  await sign(learner, 'child', code)
  await btn(learner, 'Начать').waitFor()
  await learner.evaluate(() => navigator.serviceWorker.ready.then(() => true))
  await learner.context().setOffline(true)
  await btn(learner, 'Начать').click()
  await btn(learner, 'Знаю').waitFor()
  const first = await learner.locator('.flash-face h1').innerText()
  const known = samples.find((w) => w.en === first)
  assert.ok(known)
  assert.equal(await learner.locator('.flash-back, .study-card input, .study-card .example').count(), 0)
  await shot(learner, 'front')
  await btn(learner, 'Знаю').click()
  await btn(learner, 'Я ошибся').waitFor()
  assert.equal(await learner.locator('.flash-back').innerText(), known.ru)
  await shot(learner, 'reveal')
  await learner.reload()
  await btn(learner, 'Продолжить').click()
  await btn(learner, 'Я ошибся').click()
  await btn(learner, 'Не знаю').waitFor()
  const second = await learner.locator('.flash-face h1').innerText()
  assert.ok(samples.some((w) => w.ru === second))
  await btn(learner, 'Не знаю').click()
  await btn(learner, 'Дальше').waitFor()
  assert.equal(await btn(learner, 'Я ошибся').count(), 0)
  assert.equal(await learner.locator('.flash-back').innerText(), samples.find((w) => w.ru === second).en)
  await shot(learner, 'unknown')
  await btn(learner, 'Дальше').click()
  await btn(learner, 'Знаю').click()
  await btn(learner, 'Дальше').click()
  await learner.locator('.summary').waitFor()
  assert.equal((await call('stats?child_id=' + id, undefined, token)).attempts, 0)
  await learner.context().setOffline(false)
  await learner.locator('.summary .summary-word small').first().waitFor()
  const report = await call('stats?child_id=' + id, undefined, token)
  assert.equal(report.attempts, 3)
  assert.deepEqual(report.counts, { correct: 1, wrong: 1, dont_know: 1, hint: 0 })
  await btn(phone.locator('nav'), 'Прогресс').click()
  await phone.locator('.report-word').filter({ hasText: known.en }).first().click()
  await phone.getByText('Знаю → Я ошибся').waitFor()
  await shot(phone, 'history')
  assert.deepEqual(errors, [])
  console.log(
    'PASS adult mode enabled in parent app, know/reload/mistake, unknown/next, know/next, both directions, 3 distinct grades',
  )
} catch (e) {
  await shot(learner, 'error')
  await shot(phone, 'parent-error')
  throw e
} finally {
  await b.close()
  await wk.close()
}
