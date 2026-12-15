import { fileURLToPath, URL } from 'node:url'
import { loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const threeCore = fileURLToPath(
  new URL('./node_modules/three/build/three.core.js', import.meta.url),
)

// HoloCore gets its own three.js graph so the landing page keeps the original
// NexusHero chunk payload and the chat orb stays a separate lazy chunk.
const holoThreeIsolate: Plugin = {
  name: 'holo-three-isolate',
  enforce: 'pre',
  resolveId(source, importer) {
    if (source === './three.core.js' && importer?.endsWith('three.module.js?holo')) {
      return `${threeCore}?holo`
    }
    return null
  },
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  // Hosted dev previews reach the server under their own hostname. Set
  // NEXUS_ALLOWED_HOSTS to a comma-separated list instead of editing this file.
  const allowedHosts = (process.env.NEXUS_ALLOWED_HOSTS ?? '')
    .split(',')
    .map((host) => host.trim())
    .filter(Boolean)

  return {
    plugins: [react(), holoThreeIsolate],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
        // HoloCore loads its own three.js module id so the landing page keeps
        // its original NexusHero chunk payload and HoloCore stays a clean
        // separate lazy chunk on chat home.
        'three-holo': `${fileURLToPath(
          new URL('./node_modules/three/build/three.module.js', import.meta.url),
        )}?holo`,
      },
    },
    server: {
      host: '0.0.0.0',
      allowedHosts: allowedHosts.length > 0 ? allowedHosts : undefined,
      proxy: {
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
        '/v1': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
        '^/s/': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: './src/test/setup.ts',
      fileParallelism: false,
      testTimeout: 30000,
    },
  }
})
