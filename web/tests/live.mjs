import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium, webkit } from 'playwright'
import { createHash } from 'node:crypto'
const base = process.env.SLOVIK_FRONTEND + '/'
const api = process.env.SLOVIK_API
if (!process.env.SLOVIK_NAME || !api || !base.startsWith('https://')) throw Error('Use make live')
const errors = []
const task = async (engine, role) => {
  const browser = await engine.launch({ headless: true })
  try {
    const cx = await browser.newContext({
      isMobile: true,
      hasTouch: true,
      locale: 'ru-RU',
      viewport: { width: 390, height: 844 },
    })
    const p = await cx.newPage()
    p.on('pageerror', (e) => errors.push(e.message))
    p.on('requestfailed', (r) => {
      if (!['net::ERR_ABORTED', 'cancelled'].includes(r.failure()?.errorText))
        console.log('Fetch error', new URL(r.url()).pathname, r.failure()?.errorText)
    })
    p.setDefaultTimeout(35000)
    const response = await p.goto(base + role + '/', { waitUntil: 'networkidle', timeout: 55000 })
    assert.equal(response.status(), 200)
    const hash = (v) => createHash('sha256').update(v).digest('hex')
    assert.equal(hash(await response.body()), hash(await readFile('dist/' + role + '/index.html')))
    await p.locator('.auth-field input').waitFor()
    const scope = await p.evaluate(async () => {
      const reg = await Promise.race([
        navigator.serviceWorker.ready,
        new Promise((_, reject) => setTimeout(() => reject(Error('worker timeout')), 22000)),
      ])
      return reg.scope
    })
    assert.equal(scope, base + role + '/')
    const config = await p.evaluate(async () => await (await fetch('../config.json')).json())
    assert.equal(config.api, api)
    const health = await p.evaluate(async (api) => await (await fetch(api + '/health')).json(), api)
    assert.equal(health.ok, true)
    if (role === 'parent') {
      await p
        .locator('.auth-field input')
        .fill((await readFile('../local/' + process.env.SLOVIK_NAME + '/parent-key.txt', 'utf8')).trim())
      await p.getByRole('button', { name: 'Войти', exact: true }).click()
      await p.getByRole('heading', { name: 'Семья', exact: true }).waitFor()
      console.log('Parent app login succeeded, first setup:', await p.locator('.welcome').isVisible())
      await p.getByRole('button', { name: 'Доступ', exact: true }).click()
      await p.getByText('Это устройство').waitFor()
      await p.getByRole('button', { name: 'Выйти из приложения', exact: true }).click()
      await p.getByRole('button', { name: 'Подтвердить', exact: true }).click()
      await p.locator('.auth-field input').waitFor()
      console.log('Parent logged out')
    } else {
      await cx.setOffline(true)
      await p.reload({ waitUntil: 'domcontentloaded' })
      await p.locator('.auth-field input').waitFor()
      console.log('Child PWA opens offline')
    }
    console.log('PASS', scope, engine.name(), health.version)
  } finally {
    await browser.close()
  }
}
await task(webkit, 'child')
await task(chromium, 'parent')
assert.deepEqual(errors, [])
