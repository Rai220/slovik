import { chromium, webkit } from 'playwright'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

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
for (const engine of [chromium, webkit]) {
  const { id } = await call('children', { name: 'Вика' }, token)
  const { code } = await call('children/' + id + '/code', {}, token)
  await call(
    'words/batch',
    { child_ids: [id], dry_run: false, items: [{ en: 'day', ru: 'день' }] },
    token,
  )
  const browser = await engine.launch()
  try {
    const p = await browser.newPage({
      isMobile: true,
      hasTouch: true,
      viewport: { width: 375, height: 812 },
    })
    p.setDefaultTimeout(10000)
    const sockets = [],
      errors = []
    p.on('websocket', (s) => sockets.push(s.url()))
    p.on('pageerror', (e) => errors.push(e.message))
    const btn = (name) => p.getByRole('button', { name, exact: true }).first()
    await p.addInitScript(() => {
      const send = window.fetch.bind(window)
      const Native = window.WebSocket
      let attempts = 0
      window.WebSocket = class extends Native {
        constructor(url, protocols) {
          if (++attempts === 2) throw new TypeError('Interrupted reconnect')
          super(url, protocols)
        }
      }
      window.httpLogin = 0
      window.httpPack = 0
      window.httpSync = 0
      window.fetch = async (input, init) => {
        if (String(input).endsWith('/login') && ++window.httpLogin === 1) {
          const accepted = await send(input, init)
          if (!accepted.ok) return accepted
          throw new TypeError('Lost login confirmation')
        }
        if (String(input).endsWith('/practice/sync')) window.httpSync++
        if (String(input).endsWith('/practice/pack')) {
          ++window.httpPack
          await new Promise((_, reject) =>
            init.signal.addEventListener('abort', () => reject(new TypeError('Timed out')), {
              once: true,
            }),
          )
        }
        return send(input, init)
      }
    })
    await p.goto(base + 'child/')
    await p.locator('.auth-field input').fill(code)
    await btn('Войти').click()
    await btn('Начать').click()
    assert.equal(await p.evaluate(() => window.httpLogin), 2)
    assert.equal(await p.evaluate(() => window.httpPack), 1)
    assert.equal(
      (await call('devices', undefined, token)).devices.filter((d) => d.child_id === id).length,
      1,
    )
    assert.equal(await p.locator('.offline').count(), 0)
    await btn('Попробовать').click()
    await p.locator('.answer-box input').fill('day')
    await btn('Проверить').click()
    await p.getByText('Правильно!').waitFor()
    await btn('Итоги').click()
    await p.locator('.summary-word small').first().waitFor()
    assert.equal(await p.evaluate(() => window.httpSync), 0)
    const report = await call('stats?child_id=' + id, undefined, token)
    assert.deepEqual([report.attempts, report.counts.correct], [1, 1])
    const device = (await call('devices', undefined, token)).devices.find((d) => d.child_id === id)
    await call('devices/' + device.id + '/revoke', {}, token)
    await btn('На главную').click()
    await p.locator('.auth-field').waitFor()
    assert.ok(sockets.length >= 3)
    assert.ok(sockets.every((s) => s === api.replace(/^http/, 'ws') + 'channel'))
    assert.deepEqual(errors, [])
    console.log(
      'PASS',
      engine.name(),
      'lost login receipt, stalled HTTP, reconnect, one grade and revocation',
    )
  } finally {
    await browser.close()
  }
}
