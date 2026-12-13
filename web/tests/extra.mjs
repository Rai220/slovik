import { chromium, webkit } from 'playwright'
import { readFile, mkdir } from 'node:fs/promises'
import assert from 'node:assert/strict'

const base = process.env.TEST_PAGE_ROOT
const api = process.env.TEST_API
if (!base?.startsWith('http://127.0.0.1:') || !api?.startsWith('http://127.0.0.1:'))
  throw Error('Local test only')
const pass = await readFile(process.env.TEST_KEY, 'utf8')
async function call(path, data, token) {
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
  return await r.json()
}
const { token } = await call('login', { role: 'parent', code: pass })
const btn = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' }).first()
const shot = async (p, name) => {
  await p.evaluate(() => document.fonts.ready)
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false)
  await p.screenshot({ path: '../tmp/e2e-shots/extra-' + name + '.png', fullPage: true })
}
await mkdir('../tmp/e2e-shots', { recursive: true })

for (const [engine, adult, width] of [
  [webkit, false, 390],
  [chromium, true, 320],
]) {
  const browser = await engine.launch()
  const name = adult ? 'Анна' : 'Олег'
  const initial = { name, daily: 1, lesson_size: 2, adult }
  const { id } = await call('children', initial, token)
  const { code } = await call('children/' + id + '/code', {}, token)
  const items = [
    { en: 'plane', ru: 'самолёт' },
    { en: 'boat', ru: 'лодка' },
    { en: 'train', ru: 'поезд' },
  ]
  await call('words/batch', { items, child_ids: [id], dry_run: false }, token)
  const ctx = await browser.newContext({
    isMobile: true,
    hasTouch: true,
    viewport: { width, height: adult ? 640 : 844 },
    locale: 'ru-RU',
  })
  const p = await ctx.newPage()
  p.setDefaultTimeout(8000)
  const errors = [],
    calls = []
  p.on('pageerror', (e) => errors.push(e.name))
  p.on('request', (r) => {
    if (r.method() === 'POST' && r.url().startsWith(api + 'practice/'))
      calls.push(r.url().slice(api.length))
  })
  const stats = () => call('stats?child_id=' + id, undefined, token)
  async function finish(n, introductions = 0) {
    if (!adult) {
      for (let i = 0; i < introductions; i++) {
        const before = await p.locator('.word-view h2').innerText()
        await btn(p, 'Попробовать').click()
        await p.locator('.word-view h2').filter({ hasText: before }).waitFor({ state: 'hidden' })
      }
    }
    for (let i = 0; i < n; i++) {
      if (adult) {
        await btn(p, 'Знаю').click()
        await btn(p, 'Дальше').click()
      } else {
        const ru = await p.locator('.ask-head h1').innerText()
        await p.locator('.answer-box input').fill(items.find((w) => w.ru === ru).en)
        await btn(p, 'Проверить').click()
        await p.getByText('Правильно!').waitFor()
        await btn(p, i === n - 1 ? 'Итоги' : 'Дальше').click()
      }
    }
    await p.locator('.summary').waitFor()
  }
  try {
    await p.goto(base + 'child/')
    await p.locator('.auth-field input').fill(code)
    await btn(p, 'Войти').click()
    await btn(p, 'Начать').waitFor()
    await p.evaluate(() => navigator.serviceWorker.ready.then(() => true))
    await btn(p, 'Как заниматься').click()
    const help = p.getByRole('dialog', { name: 'Как заниматься' })
    await help.getByRole('heading', { name: 'Детский режим' }).waitFor()
    await help.getByRole('heading', { name: 'Взрослый режим' }).waitFor()
    assert.match(await help.locator('.selected').innerText(), adult ? /Взрослый режим/ : /Детский режим/)
    assert.equal(await help.getByRole('button', { name: /режим/ }).count(), 0)
    await shot(p, width + '-guide')
    await btn(help, 'Понятно').click()
    await btn(p, 'Начать').click()
    await finish(1, 1)
    await btn(p, 'Учить ещё · 2 слова').waitFor()
    await btn(p, 'Повторить знакомые').waitFor()
    await shot(p, width + '-more')
    assert.deepEqual(calls, ['practice/pack', 'practice/sync'])
    await ctx.setOffline(true)
    await btn(p, 'Повторить знакомые').click()
    if (adult) await btn(p, 'Знаю').waitFor()
    else await p.locator('.ask-head h1').waitFor()
    await p.reload()
    await btn(p, 'Продолжить').click()
    await finish(1)
    await p.locator('.summary [role=status]').waitFor()
    assert.equal((await stats()).attempts, 1)
    await ctx.setOffline(false)
    await btn(p, 'Учить ещё · 2 слова').waitFor()
    assert.equal((await stats()).attempts, 2)
    await btn(p, 'На главную').click()
    await btn(p, 'Ещё 2 слова').waitFor()
    await btn(p, /Повторить знакомые/).waitFor()
    await shot(p, width + '-home')
    await btn(p, 'Ещё 2 слова').click()
    await finish(2, 2)
    await btn(p, 'Повторить ещё · 2 слова').waitFor()
    assert.equal((await stats()).attempts, 4)
    await btn(p, 'Повторить ещё · 2 слова').click()
    await finish(2)
    await btn(p, 'Повторить ещё · 2 слова').waitFor()
    await btn(p, 'На главную').click()
    await btn(p, 'Повторить слова').waitFor()
    await shot(p, width + '-all')
    const r = await stats()
    assert.deepEqual([r.attempts, r.counts.correct, r.checked], [6, 6, 3])
    const attempts = await call('attempts?child_id=' + id, undefined, token)
    assert.equal(attempts.items.filter((a) => a.extra === 'review').length, 3)
    assert.equal(attempts.items.filter((a) => a.extra === 'new').length, 2)
    assert.deepEqual(errors, [])
    console.log(
      'PASS',
      engine.name(),
      'read-only mode guide, extra new words, repeat offline, resume, unlimited after all words, correct history',
    )
  } finally {
    await browser.close()
  }
}
