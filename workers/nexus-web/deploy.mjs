#!/usr/bin/env node
// Single build and deploy path for the nexuscore-2-0 frontend Worker.
// Builds apps/web with the backend URL (NEXUS_BACKEND_URL or the laptop's
// Tailscale Funnel default), stages it in this folder, deploys, then checks
// the live HTML and bundle. Redeploys if the live files are not the fresh build.
import { execFileSync } from 'node:child_process'
import { cpSync, existsSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  DEFAULT_BACKEND_URL,
  RENDER_HOST_PATTERN,
  bundleProblems,
} from './bundle-check.mjs'

const WORKER_DIR = dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = join(WORKER_DIR, '..', '..')
const WEB_DIR = join(REPO_ROOT, 'apps', 'web')
const WEB_DIST = join(WEB_DIR, 'dist')
const WORKER_DIST = join(WORKER_DIR, 'dist')

const LIVE_ORIGIN = 'https://nexuscore-2-0.hilalinventions.workers.dev'
const ACCOUNT_ID = 'f4237d98e1afa793538c64605b9f0d72'
const DEPLOY_ATTEMPTS = 3
const BACKEND_URL =
  (process.env.NEXUS_BACKEND_URL ?? '').trim().replace(/\/+$/, '') ||
  DEFAULT_BACKEND_URL

function fail(message) {
  console.error(`Deploy check failed: ${message}`)
  process.exit(1)
}

function checkBundle(label, bundle) {
  const problems = bundleProblems(bundle, { backendUrl: BACKEND_URL })
  if (problems.length > 0) {
    fail(`${label} is wrong (${problems.join(', ')})`)
  }
}

function checkBuiltAssets() {
  const assetsDir = join(WEB_DIST, 'assets')
  if (!existsSync(assetsDir)) fail('apps/web/dist/assets was not built')
  for (const name of readdirSync(assetsDir)) {
    if (!name.endsWith('.js')) continue
    const text = readFileSync(join(assetsDir, name), 'utf8')
    if (RENDER_HOST_PATTERN.test(text)) {
      fail(`Built asset ${name} contains onrender.com`)
    }
  }
}

function readIndexBundle(indexHtml) {
  const match = indexHtml.match(/src="(\/assets\/index-[^"]+\.js)"/)
  if (!match) fail('index.html has no index-*.js script')
  return match[1]
}

function build() {
  // Remove every old output first so a stale folder cannot be deployed.
  rmSync(WEB_DIST, { recursive: true, force: true })
  rmSync(WORKER_DIST, { recursive: true, force: true })

  console.log(`Building apps/web for the backend ${BACKEND_URL}...`)
  execFileSync('npm', ['run', 'build'], {
    cwd: WEB_DIR,
    stdio: 'inherit',
    env: {
      ...process.env,
      VITE_API_BASE_URL: BACKEND_URL,
    },
  })

  const indexPath = join(WEB_DIST, 'index.html')
  if (!existsSync(indexPath)) fail('apps/web/dist/index.html was not built')
  const indexHtml = readFileSync(indexPath, 'utf8')
  const bundlePath = join(WEB_DIST, readIndexBundle(indexHtml))
  if (!existsSync(bundlePath)) fail(`bundle ${bundlePath} was not built`)
  checkBundle('Fresh build', readFileSync(bundlePath, 'utf8'))
  checkBuiltAssets()

  cpSync(WEB_DIST, WORKER_DIST, { recursive: true })
  console.log(`Fresh bundle staged: ${readIndexBundle(indexHtml)}`)
}

function cloudflareToken() {
  const fromEnv = (process.env.CLOUDFLARE_API_TOKEN ?? '').trim()
  if (fromEnv) return fromEnv
  const tokenFile = join(REPO_ROOT, 'secrets', 'cloudflare-workers-token.txt')
  if (existsSync(tokenFile)) {
    return readFileSync(tokenFile, 'utf8').replace(/\r?\n/g, '').trim()
  }
  fail('no CLOUDFLARE_API_TOKEN and no secrets/cloudflare-workers-token.txt')
}

function wranglerCommand() {
  const custom = (process.env.WRANGLER_BIN ?? '').trim()
  if (custom) return { command: custom, args: [] }
  const local = '/tmp/wrangler-cli/node_modules/.bin/wrangler'
  if (existsSync(local)) return { command: local, args: [] }
  return { command: 'npx', args: ['--yes', 'wrangler'] }
}

function deploy() {
  const { command, args } = wranglerCommand()
  execFileSync(command, [...args, 'deploy'], {
    cwd: WORKER_DIR,
    stdio: 'inherit',
    env: {
      ...process.env,
      CLOUDFLARE_API_TOKEN: cloudflareToken(),
      CLOUDFLARE_ACCOUNT_ID:
        (process.env.CLOUDFLARE_ACCOUNT_ID ?? '').trim() || ACCOUNT_ID,
      CI: 'true',
    },
  })
}

async function checkLive() {
  const bust = Date.now()
  const indexRes = await fetch(`${LIVE_ORIGIN}/?v=${bust}`, { cache: 'no-store' })
  if (!indexRes.ok) return `live HTML returned HTTP ${indexRes.status}`
  const indexHtml = await indexRes.text()
  const match = indexHtml.match(/src="(\/assets\/index-[^"]+\.js)"/)
  if (!match) return 'live HTML has no index-*.js script'
  const bundleUrl = `${LIVE_ORIGIN}${match[1]}`
  const bundleRes = await fetch(`${bundleUrl}?v=${bust}`, { cache: 'no-store' })
  if (!bundleRes.ok) return `live bundle returned HTTP ${bundleRes.status}`
  const bundle = await bundleRes.text()

  const localIndex = readFileSync(join(WORKER_DIST, 'index.html'), 'utf8')
  const localBundleName = readIndexBundle(localIndex)
  if (match[1] !== localBundleName) {
    return `live HTML serves ${match[1]} but the fresh build is ${localBundleName}`
  }
  const problems = bundleProblems(bundle, { backendUrl: BACKEND_URL })
  if (problems.length > 0) return `live bundle is wrong (${problems.join(', ')})`
  return null
}

async function main() {
  build()

  for (let attempt = 1; attempt <= DEPLOY_ATTEMPTS; attempt += 1) {
    console.log(`Deploying Worker nexuscore-2-0 (attempt ${attempt})...`)
    deploy()

    let problem = null
    try {
      problem = await checkLive()
    } catch (error) {
      problem = `could not read the live site: ${error.message}`
    }
    if (problem === null) {
      const indexHtml = readFileSync(join(WORKER_DIST, 'index.html'), 'utf8')
      console.log(`Live check passed: ${LIVE_ORIGIN} serves ${readIndexBundle(indexHtml)}`)
      return
    }
    console.error(`Live check after attempt ${attempt}: ${problem}`)
    if (attempt < DEPLOY_ATTEMPTS) {
      // Wait a moment for the Worker edge to show the new version.
      await new Promise((resolve) => setTimeout(resolve, 3000))
    }
  }

  fail(`live site still wrong after ${DEPLOY_ATTEMPTS} deploys`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    console.error(error)
    process.exit(1)
  })
}
