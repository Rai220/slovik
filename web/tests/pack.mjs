import { chromium, webkit } from 'playwright'
import { readFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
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
  return r.json()
}
const { token } = await call('login', { role: 'parent', code: pass })
const config = { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true, locale: 'ru-RU' }
const btn = (p, name) => p.getByRole('button', { name, exact: true }).first()

async function profile(items, adult = false) {
  const { id } = await call('children', { name: 'Тест', daily: 10, lesson_size: 10, adult }, token)
  const result = await call('words/batch', { child_ids: [id], dry_run: false, items }, token)
  assert.equal(result.errors.length, 0)
  const { code } = await call('children/' + id + '/code', {}, token)
  return { id, code }
}
async function login(p, code) {
  p.setDefaultTimeout(8000)
  await p.goto(base + 'child/')
  await p.locator('.auth-field input').fill(code)
  await btn(p, 'Войти').click()
  await btn(p, 'Начать').waitFor()
  await p.evaluate(() => navigator.serviceWorker.ready.then(() => true))
}

// Measure click -> DOM, including the IndexedDB commit, without Playwright actionability delays.
async function toFeedback(button, selector) {
  return button.evaluate(
    (el, sel) =>
      new Promise((ok, fail) => {
        const t = performance.now()
        const timeout = setTimeout(() => {
          observer.disconnect()
          fail(Error('Feedback blocked'))
        }, 2500)
        const observer = new MutationObserver(() => {
          if (document.querySelector(sel)) {
            clearTimeout(timeout)
            observer.disconnect()
            ok(Math.round(performance.now() - t))
          }
        })
        observer.observe(document.body, { childList: true, subtree: true })
        el.click()
      }),
    selector,
  )
}

const words = [
  { en: 'to climb', ru: 'взбираться', typed: ' TO   cLiMb ' },
  { en: "don't", ru: 'не надо', typed: 'DON’T' },
  { en: 'colour', ru: 'цвет', answers: ['color'], typed: 'color' },
  ...Array.from({ length: 7 }, (_, i) => ({ en: 'place ' + i, ru: 'место ' + i, typed: 'Place ' + i })),
]

for (const [engine, adult] of [
  [webkit, false],
  [chromium, true],
]) {
  const { id, code } = await profile(
    words.map(({ typed, ...item }) => item),
    adult,
  )
  const browser = await engine.launch()
  try {
    const p = await browser.newPage(config)
    const calls = []
    const errors = []
    const times = []
    p.on('pageerror', (e) => errors.push(e.message))
    p.on('request', (r) => {
      if (r.url().startsWith(api + 'practice/') && r.method() !== 'OPTIONS')
        calls.push(r.url().slice(api.length))
    })
    await p.addInitScript(() => {
      const send = window.fetch.bind(window)
      window.fetch = async (input, init) => {
        if (String(input).endsWith('/practice/sync'))
          await new Promise((resolve) => {
            window.releaseSync = resolve
          })
        return send(input, init)
      }
    })
    await login(p, code)
    await btn(p, 'Начать').click()
    for (let i = 0; i < 10; i++) {
      if (adult) {
        await btn(p, 'Знаю').waitFor()
        assert.equal(await p.locator('.flash-back').count(), 0)
        times.push(await toFeedback(btn(p, i === 1 ? 'Не знаю' : 'Знаю'), '.flash-back'))
        await btn(p, i === 0 ? 'Я ошибся' : 'Дальше').click()
      } else {
        while (true) {
          await p.locator('.word-view, .recall').first().waitFor()
          if (await p.locator('.recall').count()) break
          await btn(p, 'Попробовать').click()
        }
        const prompt = await p.locator('.ask-head h1').innerText()
        const item = words.find((w) => w.ru === prompt)
        assert.ok(item)
        if (item.ru === 'место 0') {
          await btn(p, 'Подсказка').click()
          times.push(await toFeedback(btn(p, 'Показать ответ'), '.feedback'))
          await p.getByText('Давай запомним').waitFor()
        } else {
          await p.locator('.answer-box input').fill(item.ru === 'место 1' ? 'typo' : item.typed)
          times.push(await toFeedback(btn(p, 'Проверить'), '.feedback'))
          await p.getByText(item.ru === 'место 1' ? 'Разберём ответ' : 'Правильно!').waitFor()
        }
        await btn(p, i === 9 ? 'Итоги' : 'Дальше').click()
      }
    }
    await p.locator('.summary').waitFor()
    await p.locator('.summary [role=status]').waitFor()
    assert.equal(await p.locator('.offline').count(), 0)
    assert.equal((await call('stats?child_id=' + id, undefined, token)).attempts, 0)
    await p.waitForFunction(() => typeof window.releaseSync === 'function')
    await p.evaluate(() => window.releaseSync())
    await p.locator('.summary-word small').first().waitFor()
    assert.deepEqual(calls, ['practice/pack', 'practice/sync'])
    const report = await call('stats?child_id=' + id, undefined, token)
    assert.equal(report.attempts, 10)
    assert.equal(report.counts.correct, 8)
    assert.equal(report.counts.wrong, 1)
    assert.equal(report.counts[adult ? 'dont_know' : 'hint'], 1)
    assert.deepEqual(errors, [])
    times.sort((a, b) => a - b)
    console.log(
      'PASS',
      engine.name(),
      adult ? 'adult' : 'written',
      '10 local checks, 1 pack + 1 sync, median',
      times[4],
      'ms, max',
      times[9],
      'ms, suspended sync does not block results',
    )
  } finally {
    await browser.close()
  }
}

// Use a real oversize dictionary and lose one fragment. The app must retry it
// under the original session and finish before advertising offline availability.
const large = Array.from({ length: 220 }, (_, i) => ({
  en: 'word ' + i,
  ru: 'значение ' + createHash('sha512').update(String(i)).digest('hex'),
}))
const { id: largeId } = await profile(large)
for (const engine of [webkit, chromium]) {
  const { code } = await call('children/' + largeId + '/code', {}, token)
  const browser = await engine.launch()
  try {
    const p = await browser.newPage(config)
    // WebKit can bypass Playwright request routing with an active worker.
    await p.addInitScript(() => {
      const send = window.fetch.bind(window)
      window.fragments = 0
      window.fetch = async (input, init) => {
        if (String(input).endsWith('/parts') && ++window.fragments === 1)
          throw new TypeError('Simulated interrupted fragment')
        return send(input, init)
      }
    })
    await login(p, code)
    assert.ok((await p.evaluate(() => window.fragments)) >= 2)
    assert.equal(await p.locator('.offline').count(), 0)
    await p.context().setOffline(true)
    await p.reload()
    await btn(p, 'Начать').click()
    await p.locator('.word-view').waitFor()
    console.log('PASS', engine.name(), '220 words, oversize download and fragment retry, offline start')
  } finally {
    await browser.close()
  }
}

// A slow checkpoint must not undo a correction, drop the last answer or replace
// the screen with an older one. The next approach is already in the receipt.
{
  const { id, code } = await profile(
    words.slice(3, 6).map(({ en, ru }) => ({ en, ru })),
    true,
  )
  await call(
    'children/' + id + '/settings',
    { name: 'Тест', adult: true, lesson_size: 2, daily: 3 },
    token,
  )
  const b = await chromium.launch()
  try {
    const p = await b.newPage(config)
    await p.addInitScript(() => {
      const send = window.fetch.bind(window)
      window.checkpoints = 0
      window.downloads = 0
      window.fetch = async (input, init) => {
        if (String(input).endsWith('/practice/pack')) window.downloads++
        const result = await send(input, init)
        if (String(input).endsWith('/practice/sync') && ++window.checkpoints === 1)
          await new Promise((resolve) => {
            window.acknowledge = resolve
          })
        return result
      }
    })
    await login(p, code)
    await btn(p, 'Начать').click()
    await btn(p, 'Знаю').click()
    await btn(p, 'Я ошибся').waitFor()
    await btn(p, 'Обновить').click()
    await p.waitForFunction(() => typeof window.acknowledge === 'function')
    await btn(p, 'Я ошибся').click()
    await btn(p, 'Знаю').click()
    await btn(p, 'Дальше').click()
    await p.locator('.summary [role=status]').waitFor()
    await p.evaluate(() => window.acknowledge())
    await p.locator('.summary-word small').first().waitFor()
    assert.deepEqual(await p.evaluate(() => [window.checkpoints, window.downloads]), [2, 1])
    const r = await call('stats?child_id=' + id, undefined, token)
    assert.deepEqual([r.attempts, r.counts.correct, r.counts.wrong], [2, 1, 1])
    await p.context().setOffline(true)
    await p.getByRole('button', { name: /Ещё подход/ }).click()
    await btn(p, 'Не знаю').click()
    await btn(p, 'Дальше').click()
    await p.locator('.summary [role=status]').waitFor()
    await p.context().setOffline(false)
    await p.locator('.summary-word small').first().waitFor()
    assert.equal((await call('stats?child_id=' + id, undefined, token)).attempts, 3)
    console.log(
      'PASS in-flight checkpoint, correction, next approach ready offline, 3 distinct attempts',
    )
  } finally {
    await b.close()
  }
}

// The parent must be able to reopen a recently viewed report without waiting
// for another round trip. Keep the cache in this signed-in component only.
{
  const browser = await chromium.launch()
  try {
    const p = await browser.newPage(config)
    p.setDefaultTimeout(10000)
    await p.goto(base + 'parent/')
    await p.locator('.auth-field input').fill(pass.trim())
    await btn(p, 'Войти').click()
    await p.locator('.person-metrics b').first().waitFor()
    const menu = p.locator('nav')
    await btn(menu, 'Словарь').click()
    await p.locator('.report-word').first().waitFor()
    const words = await p.locator('.report-word').count()
    assert.ok(words > 10)
    await btn(menu, 'Семья').click()
    await p.locator('.person-metrics b').first().waitFor()
    await p.context().setOffline(true)
    await btn(menu, 'Словарь').click()
    await p.locator('.report-word').first().waitFor({ timeout: 1200 })
    assert.equal(await p.locator('.report-word').count(), words)
    console.log('PASS reopened parent dictionary during outage from session memory')
  } finally {
    await browser.close()
  }
}
