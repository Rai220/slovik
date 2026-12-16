import fs from 'node:fs/promises'
import { createHash } from 'node:crypto'
import sharp from 'sharp'
const base = process.env.SLOVIK_BASE || '/slovik/'
if (!/^\/(?:[A-Za-z0-9._-]+\/)*$/.test(base) || base.split('/').some((s) => s === '.' || s === '..'))
  throw Error('Invalid project path')
const out = process.env.SLOVIK_DIST || 'dist'
const api = process.env.SLOVIK_API || 'http://127.0.0.1:8196/api/v1'
if (!/^https:\/\/[a-z0-9.-]+\/api\/v1$/.test(api) && !/^http:\/\/127\.0\.0\.1:\d+\/api\/v1$/.test(api))
  throw Error('Unsupported API URL')
const target = new URL(api)
const channel =
  target.hostname.endsWith('.modal.run') ||
  target.hostname.endsWith('.containerapps.ru') ||
  (target.hostname === '127.0.0.1' && process.env.SLOVIK_LOCAL_CHANNEL === '1')
const retryOrigin = channel ? ' ' + target.origin.replace(/^http/, 'ws') : ''
await fs.writeFile(out + '/config.json', JSON.stringify({ api, channel }))
await fs.writeFile(out + '/.nojekyll', '')
await fs.copyFile('node_modules/@fontsource-variable/nunito/LICENSE', out + '/Nunito-LICENSE.txt')
const manifest = JSON.parse(await fs.readFile(out + '/.vite/manifest.json', 'utf8'))
const sw = await fs.readFile('sw-template.js', 'utf8')
const mark = await fs.readFile('src/mark.svg', 'utf8')
const policy =
  "default-src 'self'; connect-src 'self' " +
  target.origin +
  retryOrigin +
  "; img-src 'self' data:; font-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; worker-src 'self'"
for (const role of ['child', 'parent']) {
  const dir = out + '/' + role
  for (const n of [180, 192, 512, 0]) {
    const size = n || 512
    const illustration = mark.replace(
      '<svg ',
      n
        ? '<svg x="64" y="58" width="384" height="384" '
        : '<svg x="96" y="90" width="320" height="320" ',
    )
    const icon = `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512"><rect width="512" height="512" fill="${role === 'child' ? '#dde8ff' : '#b5efdb'}"/>${illustration}</svg>`
    await sharp(Buffer.from(icon))
      .resize(size)
      .png()
      .toFile(dir + '/' + (n ? 'icon-' + size : 'maskable') + '.png')
  }
  const html = (await fs.readFile(dir + '/index.html', 'utf8')).replace(
    '<head>',
    `<head><link rel="preconnect" href="${new URL(api).origin}" crossorigin><meta http-equiv="Content-Security-Policy" content="${policy}">`,
  )
  await fs.writeFile(dir + '/index.html', html)
  const files = new Set([
    base + role + '/',
    base + 'config.json',
    ...['manifest.webmanifest', 'icon-192.png', 'icon-180.png', 'icon-512.png', 'maskable.png'].map(
      (x) => base + role + '/' + x,
    ),
  ])
  function include(id) {
    const e = manifest[id]
    if (files.has(base + e.file)) return
    files.add(base + e.file)
    for (const f of [...(e.css || []), ...(e.assets || [])]) files.add(base + f)
    for (const i of e.imports || []) include(i)
  }
  include(role + '/index.html')
  for (const f of await fs.readdir(out + '/assets'))
    if (f.endsWith('.woff2') || f.endsWith('.svg')) files.add(base + 'assets/' + f)
  const integrity = {}
  for (const file of files) {
    const bytes = await fs.readFile(
      out + '/' + file.slice(base.length) + (file.endsWith('/') ? 'index.html' : ''),
    )
    integrity[file] = 'sha256-' + createHash('sha256').update(bytes).digest('base64')
  }
  // Pin the API and the CSP to the same document even during a rolling Pages update.
  const version = createHash('sha256')
    .update(sw)
    .update(JSON.stringify(integrity))
    .update('shell-v2')
    .digest('hex')
    .slice(0, 12)
  const page = html.replace(
    '<head>',
    '<head><meta name="slovik-release" content="' +
      version +
      '"><meta name="slovik-api" content="' +
      api +
      '" data-channel="' +
      channel +
      '">',
  )
  const shell = base + role + '/'
  integrity[shell] = 'sha256-' + createHash('sha256').update(page).digest('base64')
  // This alternate path is intentionally outside all legacy precache manifests.
  await fs.writeFile(dir + '/index.html', page)
  await fs.writeFile(dir + '/update.html', page)
  await fs.writeFile(
    dir + '/sw.js',
    sw
      .replace('ROLE_HERE', role)
      .replace('VERSION_HERE', version)
      .replace('INTEGRITY_HERE', () => JSON.stringify(integrity))
      .replace('DOCUMENT_HERE', () => JSON.stringify(page))
      .replace('CONFIG_HERE', () => JSON.stringify({ api, channel })),
  )
}
await fs.rm(out + '/.vite', { recursive: true })
const packages = ['react', 'react-dom', 'scheduler', 'lucide-react', 'idb', 'papaparse']
let licenses = ''
for (const name of packages) {
  const path = 'node_modules/' + name + '/'
  const file = (await fs.readdir(path)).find((n) => /^licen[cs]e(\.(txt|md))?$/i.test(n))
  if (!file) throw Error('License not found for ' + name)
  licenses += '\n' + name + '\n\n' + (await fs.readFile(path + file, 'utf8')) + '\n'
}
await fs.writeFile(out + '/third-party.txt', licenses)
