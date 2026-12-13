import { webkit, chromium } from 'playwright'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
const api = process.env.TEST_API || 'http://127.0.0.1:8196/api/v1/'
const base = process.env.TEST_PAGE || 'http://127.0.0.1:5196/child/'
const call = async (path, data, token) => {
  const resp = await fetch(api + path, {
    method: data ? 'POST' : 'GET',
    body: JSON.stringify(data),
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': crypto.randomUUID(),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
    },
  })
  assert.ok(resp.ok, path + ' ' + resp.status)
  return resp.json()
}
const pass = await readFile(process.env.TEST_KEY || '../local/dev-key.txt', 'utf8')
const { token } = await call('login', { role: 'parent', code: pass })
for (const [engine, width, height] of [
  [webkit, 390, 844],
  [chromium, 320, 640],
]) {
  const { id } = await call('children', { name: 'Миша' }, token)
  const { code } = await call('children/' + id + '/code', {}, token)
  await call(
    'words/batch',
    {
      child_ids: [id],
      dry_run: false,
      items: [
        { en: 'wheel', ru: 'колесо', example: 'The front wheel is broken.' },
        {
          type: 'irregular_verb',
          en: 'go',
          ru: 'идти, ехать',
          forms: { v1: ['go'], v2: ['went'], v3: ['gone'] },
        },
      ],
    },
    token,
  )
  const b = await engine.launch()
  try {
    const ctx = await b.newContext({
      viewport: { width, height },
      isMobile: true,
      hasTouch: true,
      locale: 'ru-RU',
    })
    const page = await ctx.newPage()
    const errors = []
    page.on('pageerror', (error) => {
      errors.push(error.message)
      console.log(error.message)
    })
    page.setDefaultTimeout(6500)
    const btn = (name) => page.getByRole('button', { name, exact: true }).first().click()
    const shot = async (name) => {
      await page.evaluate(() => document.fonts.ready)
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false)
      await page.screenshot({ path: `../tmp/child-${width}-${name}.png`, fullPage: true })
    }
    await page.goto(base)
    await page.locator('input').fill(code)
    await btn('Войти')
    await page.getByText('Привет, Миша!').waitFor()
    await shot('home')
    await btn('Начать')
    for (let i = 0; i < 2; i++) {
      await page.locator('.word-view').waitFor()
      await shot('intro' + i)
      await btn('Попробовать')
    }
    await page.locator('.answer-box input').waitFor()
    await shot('question')
    await btn('К началу')
    await btn('Мои слова')
    await page.getByText('Сейчас открыт вопрос').waitFor()
    await shot('locked')
    await btn('Продолжить')
    await page.locator('.answer-box input').fill('bad')
    await ctx.setOffline(true)
    await btn('Проверить')
    await page.getByText('Разберём ответ').waitFor()
    await page.locator('.feedback h2 ins').first().waitFor()
    assert.equal((await call('stats?child_id=' + id, undefined, token)).attempts, 0)
    await shot('offline')
    if (process.env.TEST_PAGE_ROOT || base.includes('/slovik/')) {
      await page.reload()
      await page.getByText('Привет, Миша!').waitFor()
      await btn('Продолжить')
    }
    await page.getByText('Разберём ответ').waitFor()
    await ctx.setOffline(false)
    await page.locator('.feedback').waitFor()
    await shot('feedback')
    await page.locator('.feedback small').filter({ hasText: 'Повтор' }).waitFor()
    await btn('К началу')
    const r = await call('stats?child_id=' + id, undefined, token)
    assert.equal(r.attempts, 1)
    assert.equal(r.counts.wrong, 1)
    await btn('Добавить слово')
    await page.getByPlaceholder('Например, wheel').fill('daughter')
    await btn('Сохранить')
    await page.getByText(/Нужен перевод для 1/).waitFor()
    await btn('Понятно')
    await btn('Мои слова')
    await page.locator('.drafts').waitFor()
    await shot('words')
    assert.equal(errors.length, 0)
    console.log('PASS', engine.name(), width, 'offline replay, locked dictionary, draft')
  } finally {
    await b.close()
  }
}
