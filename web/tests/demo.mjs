import { chromium } from 'playwright'
import assert from 'node:assert/strict'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 1040 } })
page.setDefaultTimeout(10000)
const bad = []
page.on('pageerror', (e) => bad.push(e.message))
page.on('request', (r) => {
  if (!r.url().startsWith('http://127.0.0.1:')) bad.push(r.url().slice(0, 60))
})
try {
  await page.goto('http://127.0.0.1:8896/')
  const parent = page.frameLocator('#parent'),
    child = page.frameLocator('#child')
  await Promise.all([parent, child].map((frame) => frame.locator('.auth-field input').waitFor()))
  await page.getByText('Войти в примеры', { exact: true }).click()
  await parent.getByRole('heading', { name: 'Семья', exact: true }).waitFor()
  await child.locator('.hero').waitFor()
  await parent.locator('.person-metrics b').first().waitFor()
  await page.screenshot({ path: '../tmp/demo.png' })
  await child.locator('.hero button').click()
  for (let i = 0; i < 4; i++) {
    await child.locator('.study-card .word-view,.study-card .recall').first().waitFor()
    if (await child.locator('.recall').count()) break
    const word = await child.locator('.word-view h2').innerText()
    await child.getByRole('button', { name: 'Попробовать' }).click()
    await child.locator('.word-view h2').filter({ hasText: word }).waitFor({ state: 'hidden' })
  }
  await child.locator('.answer-box input').fill('demo')
  await page.locator('#network').click()
  await page.getByText('Включить сервер', { exact: true }).waitFor()
  await child.getByRole('button', { name: 'Проверить', exact: true }).click()
  await child.getByText('Разберём ответ').waitFor()
  await child.getByRole('button', { name: 'Обновить', exact: true }).click()
  await child.getByText(/Сервер пока не ответил/).waitFor()
  await page.locator('#network').click()
  await child.locator('.feedback small').filter({ hasText: 'Повтор' }).waitFor()
  await page.getByText('+1 день', { exact: true }).click()
  await page.locator('#state').filter({ hasText: '+1' }).waitFor()
  assert.deepEqual(bad, [])
  console.log('PASS debug two panes, API off/on replay, virtual day, no external requests')
} catch (e) {
  await page.screenshot({
    path: '../tmp/demo-fail.png',
    mask: [
      page.locator('iframe').first().contentFrame().locator('input'),
      page.locator('iframe').nth(1).contentFrame().locator('input'),
    ],
  })
  throw e
} finally {
  await browser.close()
}
