import { chromium, webkit } from 'playwright'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
const base = process.env.TEST_PAGE_ROOT
const api = process.env.TEST_API
if (!base?.startsWith('http://127.0.0.1:') || !api?.startsWith('http://127.0.0.1:'))
  throw Error('Test environment required')
const pass = (await readFile(process.env.TEST_KEY, 'utf8')).trim()
const c = await chromium.launch()
const w = await webkit.launch()
const mobile = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, locale: 'ru-RU' }
const main = await c.newPage(mobile),
  friend = await w.newPage({ ...mobile, viewport: { width: 320, height: 670 } }),
  pupil = await c.newPage(mobile)
const errors = []
const btn = (p, name) => p.getByRole('button', { name, exact: true }).first()
const click = (p, name) => btn(p, name).click()
async function signin(page, role, code) {
  await page.goto(base + role + '/')
  await page.locator('.auth-field input').fill(code)
  await click(page, 'Войти')
  await page.locator(role === 'parent' ? '.parent-main' : '.child-main').waitFor()
}
async function shot(page, name) {
  await page.evaluate(() => document.fonts.ready)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.screenshot({
    path: '../tmp/e2e-shots/independent-' + name + '.png',
    fullPage: true,
    mask: [page.locator('.secret,.personal-key,.pair strong,.auth-field input')],
  })
}
const URLs = []
for (const page of [main, friend, pupil]) {
  page.setDefaultTimeout(9500)
  page.on('pageerror', () => errors.push('client error'))
  page.on('request', (r) => URLs.push(r.url().split('#')[0]))
}
let stage = 'login'
try {
  await signin(main, 'parent', pass)
  const original = await main.locator('.profiles button').count()
  await click(main.locator('nav'), 'Доступ')
  await click(main, 'Пригласить другую семью')
  await main.getByPlaceholder('Например, для друга').fill('Учебная семья')
  await click(main, 'Создать приглашение')
  const url = await main.locator('.invitation-url').innerText()
  assert.ok(url.startsWith(base + 'parent/#join=FAM-'))
  await shot(main, 'invitation')
  await click(main, 'Готово')
  await main.getByText('Учебная семья', { exact: true }).waitFor()
  await click(main, 'Показать ссылку')
  assert.ok((await main.locator('.invitation-url').innerText()) === url)
  await click(main, 'Готово')
  stage = 'two browsers'
  await main.goto(url)
  await main.getByText('Вернуться к своей семье').waitFor()
  await click(main, 'Вернуться к своей семье')
  await main.locator('.parent-main').waitFor()
  await friend.goto(url)
  await friend.locator('.personal-key').waitFor()
  assert.equal(new URL(friend.url()).hash, '')
  await shot(friend, 'accept')
  const secret = await friend.locator('.personal-key').innerText()
  assert.ok(secret.replaceAll('-', '').length === 24)
  assert.ok(!url.includes(secret))
  assert.ok(await btn(friend, 'Активировать семью').isDisabled())
  await friend.getByLabel('Ключ сохранён').check()
  await click(friend, 'Активировать семью')
  await friend.locator('.welcome').waitFor()
  await shot(friend, 'new')
  assert.ok(!URLs.some((u) => u.includes('FAM-') || u.includes(secret)))
  await click(friend.locator('nav'), 'Доступ')
  await friend.getByText('Это устройство').waitFor()
  assert.equal(await friend.locator('.invites').count(), 0)
  assert.equal(await friend.locator('.access-line').count(), 1)
  await click(friend.locator('nav'), 'Семья')
  stage = 'separate child'
  await click(friend, 'Создать профиль')
  await friend.getByPlaceholder('Как обращаться к ребёнку?').fill('Новый ученик')
  await click(friend.locator('dialog'), 'Создать профиль')
  const first = await friend.locator('.pair strong').innerText()
  await friend.getByText('Без срока действия · Один вход').waitFor()
  await shot(friend, 'code')
  await click(friend, 'Готово')
  await friend.getByRole('heading', { name: 'Новый ученик' }).waitFor()
  await friend.reload()
  await click(friend, 'Код входа')
  assert.ok((await friend.locator('.pair strong').innerText()) === first)
  await click(friend, 'Заменить код')
  await friend.waitForFunction((previous) => {
    const active = document.querySelector('.pair strong')?.textContent
    return active && active !== previous
  }, first)
  const second = await friend.locator('.pair strong').innerText()
  assert.ok(first !== second)
  await click(friend, 'Готово')
  await pupil.goto(base + 'child/')
  await pupil.locator('.auth-field input').fill(first)
  await click(pupil, 'Войти')
  await pupil.getByText('Код неверный, уже использован или заменён.').waitFor()
  await pupil.locator('.auth-field input').fill(second)
  await click(pupil, 'Войти')
  await pupil.getByText('Привет, Новый ученик!').waitFor()
  await shot(pupil, 'learner')
  await click(friend.locator('nav'), 'Доступ')
  await click(friend, 'Выйти из приложения')
  await click(friend, 'Подтвердить')
  await friend.locator('.auth-field input').waitFor()
  stage = 'used link blocked'
  await friend.goto(url)
  await friend.getByText(/Приглашение отозвано/).waitFor()
  assert.equal(await friend.locator('.personal-key').count(), 0)
  await click(friend, 'Войти с личным ключом')
  await friend.locator('.auth-field input').fill(secret)
  await click(friend, 'Войти')
  await friend.getByRole('heading', { name: 'Новый ученик' }).waitFor()
  assert.equal(await friend.locator('.profiles button').count(), 2)
  await main.reload()
  await main.getByRole('heading', { name: 'Семья', exact: true }).waitFor()
  assert.equal(await main.locator('.profiles button').count(), original)
  assert.equal(await main.getByText('Новый ученик').count(), 0)
  await click(main.locator('nav'), 'Доступ')
  await main.locator('.invites').waitFor()
  assert.equal(await main.getByText('Учебная семья', { exact: true }).count(), 0)
  stage = 'cancel pending'
  await click(main, 'Пригласить другую семью')
  await click(main, 'Создать приглашение')
  await main.locator('.invitation-url').waitFor()
  await click(main, 'Готово')
  await click(main, 'Отозвать приглашение')
  await click(main.locator('dialog'), 'Отозвать')
  await main.locator('.invites .access-line').waitFor({ state: 'hidden' })
  assert.deepEqual(errors, [])
  console.log(
    'PASS separate admin browsers, invitation acceptance, private key login, own child, no shared profiles, replacement and revocation',
  )
} catch (e) {
  console.error('Failed in', stage)
  for (const [i, page] of [main, friend, pupil].entries()) await shot(page, 'error-' + i).catch(() => {})
  throw e
} finally {
  await w.close()
  await c.close()
}
