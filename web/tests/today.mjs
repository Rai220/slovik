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
  await p.screenshot({
    path: '../tmp/e2e-shots/today-' + name + '.png',
    fullPage: true,
    animations: 'disabled',
  })
}
await mkdir('../tmp/e2e-shots', { recursive: true })

for (const [engine, adult, width] of [
  [webkit, false, 390],
  [chromium, true, 320],
]) {
  const browser = await engine.launch()
  const { id } = await call('children', { name: 'Тест', daily: 1, lesson_size: 10, adult }, token)
  const { code } = await call('children/' + id + '/code', {}, token)
  await call(
    'words/batch',
    { child_ids: [id], dry_run: false, items: [{ en: 'book', ru: 'книга' }] },
    token,
  )
  const ctx = await browser.newContext({
    isMobile: true,
    hasTouch: true,
    viewport: { width, height: width === 320 ? 640 : 844 },
    locale: 'ru-RU',
  })
  const p = await ctx.newPage()
  const errors = []
  p.on('pageerror', (e) => errors.push(e.message))
  p.setDefaultTimeout(8000)
  const click = (name) => btn(p, name).click()
  const stats = () => call('stats?child_id=' + id, undefined, token)
  const learn = 'Мне надо сегодня это выучить'
  try {
    await p.goto(base + 'child/')
    await p.locator('.auth-field input').fill(code)
    await click('Войти')
    await btn(p, 'Начать').waitFor()
    await p.evaluate(() => navigator.serviceWorker.ready.then(() => true))
    // Parent assigns another word after the device is already showing the first snapshot.
    await call(
      'words/batch',
      { child_ids: [id], dry_run: false, items: [{ en: 'uncle', ru: 'дядя' }] },
      token,
    )
    await click(/Новые в словаре/)
    await p
      .locator('.word-row strong')
      .getByText('дядя', { exact: true })
      .or(p.locator('.word-row strong').filter({ hasText: 'дядя' }))
      .first()
      .waitFor()
    assert.equal(await p.locator('.word-row').count(), 2)
    await click('Добавить слово')
    const dlg = p.getByRole('dialog')
    await dlg.getByPlaceholder('Например, wheel').fill('mother')
    await dlg.getByPlaceholder('колесо').fill('мама')
    await btn(dlg, learn).click()
    await btn(dlg, 'Сохранить').click()
    await btn(dlg, 'Понятно').click()
    await btn(p, 'Учить сегодня').waitFor()
    await click(/Добавлены мной/)
    assert.equal(await p.locator('.word-row').count(), 1)
    await click(/Задано/)
    assert.equal(await p.locator('.word-row').count(), 2)
    await shot(p, width + '-button')
    const item = p.locator('.library-entry').filter({ hasText: 'дядя' })
    await btn(item, learn).click()
    await item.locator('[aria-pressed=true]').waitFor()
    await click(/На сегодня 2/)
    assert.equal(await p.locator('.word-row').count(), 2)
    await shot(p, width + '-library')
    await click('Главная')
    await btn(p, /Учить свои слова/).waitFor()
    await shot(p, width + '-home')
    await ctx.setOffline(true)
    await click('Учить сегодня')
    if (!adult) {
      await p
        .locator('.word-view h2')
        .getByText('mother')
        .or(p.locator('.word-view h2').filter({ hasText: 'mother' }))
        .first()
        .waitFor()
      await click('Попробовать')
      await p.locator('.word-view h2').filter({ hasText: 'uncle' }).waitFor()
      await click('Попробовать')
    }
    const sequence = ['mother', 'uncle', 'mother', 'uncle', 'mother', 'mother']
    for (const [index, word] of sequence.entries()) {
      if (adult) {
        await btn(p, 'Знаю').waitFor()
        assert.equal(
          await p.locator('.flash-face h1').innerText(),
          index === 2 || index === 5 ? 'мама' : index === 3 ? 'дядя' : word,
        )
        await click('Знаю')
        await btn(p, 'Я ошибся').waitFor()
        if (index === 2) {
          await p.reload()
          await click('Продолжить тренировку')
          await click('Я ошибся')
        } else await click('Дальше')
      } else {
        assert.equal(await p.locator('.ask-head h1').innerText(), word === 'mother' ? 'мама' : 'дядя')
        await p.locator('.answer-box input').fill(index === 2 ? 'miss' : word)
        await click('Проверить')
        await p.locator('.feedback').waitFor()
        if (index === 2) {
          await p.reload()
          await click('Продолжить тренировку')
          await p.getByText('Разберём ответ').waitFor()
          await shot(p, width + '-mistake')
        }
        await click(index === 5 ? 'Итоги' : 'Дальше')
      }
    }
    await p.getByRole('heading', { name: 'Слова закреплены!' }).waitFor()
    assert.equal((await stats()).attempts, 0)
    await ctx.setOffline(false)
    await p.locator('.summary-word small').first().waitFor()
    const r = await stats()
    assert.deepEqual([r.attempts, r.counts.correct, r.counts.wrong], [6, 5, 1])
    await shot(p, width + '-done')
    await click('На главную')
    await p.getByText('Все отмеченные слова закреплены.').waitFor()
    assert.equal(await btn(p, 'Учить сегодня').count(), 0)
    await click(/Новые в словаре/)
    await p.locator('.word-row strong').filter({ hasText: 'книга' }).waitFor()
    await p.waitForFunction(() => document.querySelectorAll('.word-row').length === 1)
    await click(/На сегодня 2/)
    assert.equal(await p.locator('.word-row').count(), 2)
    assert.equal(await p.getByText(/Закреплено сегодня/).count(), 2)
    await p
      .getByText(/Закреплено сегодня/)
      .first()
      .click()
    await p.waitForFunction(() => document.querySelectorAll('.word-row').length === 1)
    assert.deepEqual(errors, [])
    console.log(
      'PASS',
      engine.name(),
      'dictionary refresh, own and assigned words, two in a daily drill, mistake resets only one, offline restart, completion, unmark',
    )
  } catch (e) {
    await p.screenshot({
      path: '../tmp/e2e-shots/today-error-' + width + '.png',
      fullPage: true,
      animations: 'disabled',
    })
    throw e
  } finally {
    await browser.close()
  }
}

// A learner may already have an open, ordinary packet. Switching must preserve
// the answer it accepted while leaving the next unfinished question ungraded.
{
  const { id } = await call('children', { name: 'Тест', daily: 2, lesson_size: 4 }, token)
  const { code } = await call('children/' + id + '/code', {}, token)
  await call(
    'words/batch',
    {
      child_ids: [id],
      dry_run: false,
      items: [
        { en: 'cloud', ru: 'облако' },
        { en: 'sky', ru: 'небо' },
        { en: 'rain', ru: 'дождь' },
      ],
    },
    token,
  )
  const b = await chromium.launch()
  const p = await b.newPage({
    viewport: { width: 375, height: 812 },
    isMobile: true,
    hasTouch: true,
    locale: 'ru-RU',
  })
  const click = (name) => btn(p, name).click()
  p.setDefaultTimeout(9500)
  try {
    await p.goto(base + 'child/')
    await p.locator('.auth-field input').fill(code)
    await click('Войти')
    await btn(p, 'Начать').waitFor()
    await click('Добавить слово')
    await p.getByPlaceholder('Например, wheel').fill('father')
    await p.getByPlaceholder('колесо').fill('папа')
    await click('Сохранить')
    await click('Понятно')
    await btn(p, /Учить свои слова/).waitFor()
    await shot(p, 'personal')
    await click('Начать')
    await p.locator('.word-view h2').filter({ hasText: 'father' }).waitFor()
    await click('Попробовать')
    await p.locator('.word-view h2').filter({ hasText: 'father' }).waitFor({ state: 'hidden' })
    await click('Попробовать')
    await p.locator('.answer-box input').fill('father')
    await click('Проверить')
    await click('Дальше')
    await p.locator('.answer-box input').waitFor()
    await click('К началу')
    await click('Мои слова')
    const row = p.locator('.library-entry').filter({ hasText: 'папа' })
    await btn(row, 'Мне надо сегодня это выучить').click()
    await btn(p, 'Учить сегодня').waitFor()
    await click('Учить сегодня')
    await click('Сохранить и перейти')
    await p.locator('.drill-hint').waitFor()
    for (let i = 0; i < 2; i++) {
      await p.locator('.ask-head h1').filter({ hasText: 'папа' }).waitFor()
      await p.locator('.answer-box input').fill('father')
      await click('Проверить')
      await click(i === 1 ? 'Итоги' : 'Дальше')
    }
    await p.locator('.summary-word small').first().waitFor()
    const result = await call('stats?child_id=' + id, undefined, token)
    assert.deepEqual([result.attempts, result.counts.correct, result.counts.wrong], [3, 3, 0])
    await btn(p, /Учить новые/).waitFor()
    console.log(
      'PASS personal word at the front of normal plan, switch from ordinary question without penalty, new words still available',
    )
  } catch (e) {
    await p.screenshot({ path: '../tmp/e2e-shots/today-switch-error.png', fullPage: true })
    throw e
  } finally {
    await b.close()
  }
}
