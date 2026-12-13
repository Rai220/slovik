import { chromium, webkit } from 'playwright'
const base = process.env.URL || 'http://127.0.0.1:5196'
for (const engine of [chromium, webkit]) {
  const b = await engine.launch()
  for (const [role, width, height] of engine === chromium
    ? [
        ['child', 390, 844],
        ['parent', 1280, 808],
      ]
    : [
        ['child', 320, 568],
        ['parent', 393, 825],
      ]) {
    const p = await b.newPage({ viewport: { width, height }, isMobile: width < 700 })
    p.on('pageerror', (e) => console.log(e.message))
    await p.goto(base + '/' + role + '/')
    await p.locator('input').first().waitFor({ timeout: 8000 })
    await p.evaluate(() => document.fonts.ready)
    await p.screenshot({ path: `../tmp/login-${role}-${width}.png`, fullPage: true })
    await p.close()
  }
  await b.close()
}
