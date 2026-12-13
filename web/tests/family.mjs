import { chromium, webkit } from 'playwright'
import { readFile, mkdir } from 'node:fs/promises'
import assert from 'node:assert/strict'
const base = process.env.TEST_PAGE_ROOT || 'http://127.0.0.1:4296/slovik/'
const api = process.env.TEST_API || 'http://127.0.0.1:8296/api/v1/'
if (!base.startsWith('http://127.0.0.1:') || !api.startsWith('http://127.0.0.1:'))
  throw Error('Local test only')
const parentKey = (await readFile(process.env.TEST_KEY || '../tmp/e2e-parent.txt', 'utf8')).trim()
const out = '../tmp/e2e-shots'
await mkdir(out, { recursive: true })
const errors = []
let step = 'init'
const c = await chromium.launch(),
  w = await webkit.launch()
const android = await c.newContext({
  viewport: { width: 393, height: 851 },
  isMobile: true,
  hasTouch: true,
  locale: 'ru-RU',
  userAgent:
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Mobile Safari/537.36',
})
const chrome = await c.newContext({ viewport: { width: 1360, height: 900 }, locale: 'ru-RU' })
const ios = await w.newContext({
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
  locale: 'ru-RU',
  userAgent:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1',
})
const phone = await android.newPage(),
  p = await chrome.newPage(),
  kid = await ios.newPage()
function listen(page) {
  page.on('pageerror', (e) => {
    errors.push(e.message)
    console.error('page', e.message)
  })
  page.on('console', (m) => {
    if (m.type() === 'error' && !m.text().includes('Failed to load resource'))
      console.error(m.text().slice(0, 140))
  })
  page.setDefaultTimeout(9000)
}
for (const page of [p, phone, kid]) listen(page)
const shot = async (page, name) => {
  await page.evaluate(() => document.fonts.ready)
  assert.ok(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    name + ' overflows',
  )
  await page.screenshot({
    path: out + '/' + name + '.png',
    fullPage: true,
    mask: [page.locator('.pair strong,.secret')],
  })
}
const btn = (page, name) => page.getByRole('button', { name, exact: true }).first()
const click = async (page, name) => btn(page, name).click()
async function login(page, app, code) {
  await page.goto(base + app + '/')
  await page.locator('.auth-field input').fill(code)
  await click(page, 'Войти')
  await page.locator(app === 'parent' ? '.parent-main' : '.child-main').waitFor()
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => true))
}
async function create(person, first) {
  await click(p, first ? 'Создать профиль' : 'Новый профиль')
  await p.getByPlaceholder('Как обращаться к ребёнку?').fill(person)
  await click(p.locator('dialog'), 'Создать профиль')
  const value = await p.locator('.pair strong').innerText()
  assert.match(value, /^....-....$/)
  await click(p, 'Готово')
  await p.getByRole('heading', { name: person, exact: true }).waitFor()
  return value
}
try {
  step = 'parent boot'
  await login(p, 'parent', parentKey)
  await p.locator('.welcome').waitFor()
  await shot(p, 'empty-parent')
  step = 'profiles'
  const code = await create('Аня', true)
  await create('Петя', false)
  await click(p, 'Все дети')
  await p.locator('.person').nth(1).waitFor()
  step = 'import'
  await click(p, 'Добавить слова')
  await click(p, 'Все дети')
  await click(p, 'Список или CSV')
  await p.getByLabel('Список слов').fill('wheel — колесо\ngo | went | gone — идти, ехать')
  await click(p, 'Разобрать список')
  await p.getByPlaceholder('Например, урок 5').fill('Урок 5')
  await click(p, 'Предпросмотр')
  await btn(p, 'Подтвердить · 2').waitFor()
  await shot(p, 'preview')
  await click(p, 'Подтвердить · 2')
  await p.getByText('Слова сохранены').waitFor()
  await click(p, 'Готово')
  await p.getByText('0 из 2', { exact: true }).first().waitFor()
  step = 'child boot'
  await login(kid, 'child', code)
  await kid.getByText('Привет, Аня!').waitFor()
  await shot(kid, 'home')
  await click(kid, 'Начать')
  for (let i = 0; i < 2; i++) {
    await btn(kid, 'Попробовать').waitFor()
    await kid.locator('.word-view').waitFor()
    if (await kid.locator('.verb-table').count()) await shot(kid, 'verb')
    await click(kid, 'Попробовать')
    await kid.locator('.study-card button:disabled').first().waitFor({ state: 'hidden' })
  }
  step = 'practice'
  for (let i = 0; i < 4; i++) {
    const label = await kid.locator('.ask-head .pill').innerText()
    const answer = label.includes('V1')
      ? 'go'
      : label.includes('V2')
        ? 'went'
        : label.includes('V3')
          ? 'went'
          : 'wheel'
    await kid.locator('.answer-box input').fill(answer)
    await click(kid, 'Проверить')
    await kid.locator('.feedback').waitFor()
    if (label.includes('V3')) {
      await shot(kid, 'wrong-v3')
      assert.equal(await kid.locator('.feedback h2').innerText(), 'gone')
    }
    await click(kid, i === 3 ? 'Итоги' : 'Дальше')
  }
  await kid.locator('.summary .summary-word small').first().waitFor()
  await shot(kid, 'summary')
  await click(kid, 'На главную')
  await click(kid, 'Добавить слово')
  await kid.getByPlaceholder('Например, wheel').fill('daughter')
  await click(kid, 'Сохранить')
  await kid.getByText(/Нужен перевод для 1/).waitFor()
  await click(kid, 'Понятно')
  step = 'android'
  await login(phone, 'parent', parentKey)
  await phone.getByText('1 из 2', { exact: true }).waitFor()
  await shot(phone, 'android-home')
  await click(phone, 'От детей')
  await click(phone, 'Дополнить')
  await phone.getByPlaceholder('колесо').fill('дочь')
  await click(phone, 'Предпросмотр')
  await click(phone, 'Подтвердить · 1')
  await click(phone, 'Готово')
  await phone.getByText('0 из 3', { exact: true }).waitFor()
  await shot(phone, 'android-home2')
  step = 'report'
  await click(p, 'Обновить')
  await p.getByText('1 из 2', { exact: true }).waitFor()
  await shot(p, 'dashboard')
  await click(p.locator('.person').first(), 'Прогресс')
  await p.locator('.metric-grid').waitFor()
  await p.locator('.report-word').filter({ hasText: 'идти, ехать' }).waitFor()
  await shot(p, 'report')
  await p.locator('.report-word').filter({ hasText: 'идти, ехать' }).click()
  await p.locator('.event.miss').waitFor()
  assert.equal(await p.locator('.event.miss dd').first().innerText(), 'went')
  assert.equal(await p.locator('.event.miss dd').nth(1).innerText(), 'gone')
  await shot(p, 'details')
  await click(p, 'Закрыть')
  await click(phone.locator('nav'), 'Прогресс')
  await click(phone, 'Аня')
  await phone.locator('.metric-grid').first().waitFor()
  await click(phone, '7 дней')
  await phone.locator('.bars').first().waitFor()
  await shot(phone, 'android-report')
  step = 'starter'
  await click(phone.locator('nav'), 'Словарь')
  await click(phone, '30 глаголов')
  await phone.locator('.edit-row').nth(29).waitFor()
  await click(phone, 'Предпросмотр')
  await btn(phone, 'Подтвердить · 30').waitFor()
  await click(phone, 'Назад')
  step = 'manual access'
  await click(phone.locator('nav'), 'Доступ')
  await phone.getByText('Это устройство').waitFor()
  await shot(phone, 'access')
  await click(phone, 'Новый ключ')
  await click(phone.locator('dialog'), 'Аня')
  await phone.getByLabel('Читать слова и отчёты').check()
  await click(phone, 'Создать ключ')
  const key = await phone.locator('.secret').innerText()
  await click(phone, 'Готово')
  const headers = { Authorization: 'Bearer ' + key }
  const resp = await fetch(api + 'children', { headers })
  const names = await resp.json()
  assert.deepEqual(
    names.map((x) => x.name),
    ['Аня'],
  )
  await click(phone, 'Отозвать')
  await click(phone, 'Подтвердить')
  await phone.getByText('Подключённых агентов нет.', { exact: false }).waitFor()
  assert.equal((await fetch(api + 'children', { headers })).status, 401)
  assert.deepEqual(errors, [])
  console.log(
    'PASS desktop + Android parent, mobile WebKit child, two profiles, shared list, wrong V3, report and draft, 30 verbs, restricted key',
  )
} catch (e) {
  console.error('Failed step', step)
  for (const [i, page] of [p, phone, kid].entries())
    if (!page.isClosed()) await shot(page, 'fail-' + i).catch(() => {})
  throw e
} finally {
  await c.close()
  await w.close()
}
