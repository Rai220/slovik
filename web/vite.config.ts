import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
export default defineConfig(({ command, isPreview }) => ({
  appType: 'mpa',
  base: isPreview || command === 'build' ? process.env.SLOVIK_BASE || '/slovik/' : '/',
  plugins: [react()],
  build: {
    outDir: process.env.SLOVIK_DIST || 'dist',
    target: 'safari16',
    manifest: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      input: { child: resolve('child/index.html'), parent: resolve('parent/index.html') },
    },
  },
}))
