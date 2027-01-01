import { fileURLToPath, URL } from 'node:url'
import { loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { normalizeApiBaseUrl, resolveBuildApiBaseUrl } from './src/lib/backendConfig'
import { countBackendRoutes } from '../../workers/nexus-web/route-count.mjs'

// Read the expected backend route count from the backend code at build time.
// The frontend uses it to notice a backend that is running an older build.
const repoRoot = fileURLToPath(new URL('../..', import.meta.url))
const expectedBackendRoutes = countBackendRoutes(repoRoot)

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

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const rawApiBase = process.env.VITE_API_BASE_URL ?? env.VITE_API_BASE_URL
  // Production builds always resolve to the live Railway backend. A missing
  // env is fine and defaults to Railway; a dead or non-Railway host stops the
  // build before a bad bundle can exist.
  const buildApiBase =
    command === 'build'
      ? resolveBuildApiBaseUrl(rawApiBase)
      : normalizeApiBaseUrl(rawApiBase)
  if (command === 'build') {
    console.log(
      `Nexus web API base: ${buildApiBase || 'same-origin (relative /api on the page host)'}`,
    )
    console.log(`Nexus web expected backend routes: ${expectedBackendRoutes}`)
  }
  // Hosted dev previews reach the server under their own hostname. Set
  // NEXUS_ALLOWED_HOSTS to a comma-separated list instead of editing this file.
  const allowedHosts = (process.env.NEXUS_ALLOWED_HOSTS ?? '')
    .split(',')
    .map((host) => host.trim())
    .filter(Boolean)

  const define: Record<string, string> = {
    'import.meta.env.VITE_EXPECTED_BACKEND_ROUTES': JSON.stringify(
      String(expectedBackendRoutes),
    ),
  }
  if (command === 'build') {
    define['import.meta.env.VITE_API_BASE_URL'] = JSON.stringify(buildApiBase)
    // An empty build base is a same-origin build on purpose; apiBaseUrl()
    // needs to tell that apart from a missing value.
    define['import.meta.env.VITE_API_BASE_SAME_ORIGIN'] = JSON.stringify(
      buildApiBase === '' ? 'true' : 'false',
    )
  }

  return {
    plugins: [react(), holoThreeIsolate],
    define,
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
