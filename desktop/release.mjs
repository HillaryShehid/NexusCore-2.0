#!/usr/bin/env node
// Build, verify and publish a Nexus desktop release.
//
//   npm run release                 bump patch, build Windows NSIS, publish to the feed
//   npm run release -- --bump minor bump minor instead of patch
//   npm run release -- --version 1.0.2  set an exact version
//   npm run release -- --no-bump    build and publish the current package.json version
//   npm run release -- --build-only bump, build and verify, but do not publish
//
// The feed is the public downloads branch `downloads/nexus-desktop-latest-build`.
// It holds latest.yml, the NSIS installer and the installer blockmap at its root.
// The app reads it anonymously over raw.githubusercontent.com, so updates work
// without code signing and without any GitHub login on the user's laptop.

import crypto from 'node:crypto'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const DESKTOP_DIR = path.dirname(fileURLToPath(import.meta.url))
const RELEASE_DIR = path.join(DESKTOP_DIR, 'release')
const DEFAULT_REPO = 'HillaryShehid/NexusCore-2.0'
const DEFAULT_FEED_BRANCH = 'downloads/nexus-desktop-latest-build'
const DEFAULT_FEED_URL = `https://raw.githubusercontent.com/${DEFAULT_REPO}/${DEFAULT_FEED_BRANCH}/`

function fail(message) {
  console.error(`\nERROR: ${message}`)
  process.exit(1)
}

function parseArgs(argv) {
  const options = {
    bump: null,
    version: null,
    noBump: false,
    buildOnly: false,
    skipBuild: false,
    skipVerify: false,
    repo: process.env.NEXUS_RELEASE_REPO || DEFAULT_REPO,
    branch: process.env.NEXUS_FEED_BRANCH || DEFAULT_FEED_BRANCH,
  }
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i]
    if (arg === '--bump') {
      options.bump = argv[++i]
      if (!['patch', 'minor', 'major'].includes(options.bump)) fail('--bump must be patch, minor or major')
    } else if (arg === '--version') {
      options.version = argv[++i]
      if (!/^\d+\.\d+\.\d+$/.test(options.version || '')) fail('--version must look like 1.2.3')
    } else if (arg === '--no-bump') {
      options.noBump = true
    } else if (arg === '--build-only') {
      options.buildOnly = true
    } else if (arg === '--skip-build') {
      options.skipBuild = true
    } else if (arg === '--skip-verify') {
      options.skipVerify = true
    } else if (arg === '--repo') {
      options.repo = argv[++i]
      if (!/^[^/\s]+\/[^/\s]+$/.test(options.repo || '')) fail('--repo must look like owner/repo')
    } else if (arg === '--branch') {
      options.branch = argv[++i]
    } else if (arg === '--help' || arg === '-h') {
      console.log(`Usage: node release.mjs [--bump patch|minor|major] [--version x.y.z] [--no-bump] [--build-only] [--skip-build] [--skip-verify]`)
      process.exit(0)
    } else {
      fail(`Unknown argument: ${arg}`)
    }
  }
  return options
}

function bumpVersion(current, kind) {
  const [major, minor, patch] = current.split('.').map(Number)
  if (kind === 'major') return `${major + 1}.0.0`
  if (kind === 'minor') return `${major}.${minor + 1}.0`
  return `${major}.${minor}.${patch + 1}`
}

async function readJson(file) {
  return JSON.parse(await fsp.readFile(file, 'utf8'))
}

async function writeJson(file, value) {
  await fsp.writeFile(file, `${JSON.stringify(value, null, 2)}\n`, 'utf8')
}

function run(command, args, { cwd = DESKTOP_DIR, env = process.env, capture = false } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    env,
    encoding: 'utf8',
    stdio: capture ? ['ignore', 'pipe', 'pipe'] : 'inherit',
  })
  if (result.error) fail(`${command} failed to start: ${result.error.message}`)
  if (result.status !== 0) {
    if (capture) {
      if (result.stdout) process.stdout.write(result.stdout)
      if (result.stderr) process.stderr.write(result.stderr)
    }
    fail(`${command} ${args.join(' ')} exited with code ${result.status}`)
  }
  return result
}

// Parse the small, fixed shape of electron-builder's latest.yml without adding
// a YAML dependency.
function parseLatestYml(text) {
  const result = { version: null, files: [], path: null, sha512: null, releaseDate: null }
  let section = null
  let current = null
  for (const rawLine of text.split(/\r?\n/)) {
    if (!rawLine.trim()) continue
    if (/^version:/.test(rawLine)) {
      result.version = rawLine.replace(/^version:\s*/, '').replace(/^['"]|['"]$/g, '').trim()
    } else if (/^files:/.test(rawLine)) {
      section = 'files'
    } else if (/^path:/.test(rawLine)) {
      section = null
      result.path = rawLine.replace(/^path:\s*/, '').replace(/^['"]|['"]$/g, '').trim()
    } else if (/^sha512:/.test(rawLine)) {
      result.sha512 = rawLine.replace(/^sha512:\s*/, '').replace(/^['"]|['"]$/g, '').trim()
    } else if (/^releaseDate:/.test(rawLine)) {
      result.releaseDate = rawLine.replace(/^releaseDate:\s*/, '').replace(/^['"]|['"]$/g, '').trim()
    } else if (section === 'files') {
      const trimmed = rawLine.trim()
      if (trimmed.startsWith('- url:') || trimmed.startsWith('url:')) {
        current = { url: trimmed.replace(/^-?\s*url:\s*/, '').replace(/^['"]|['"]$/g, '').trim(), sha512: null, size: null }
        result.files.push(current)
      } else if (current && trimmed.startsWith('sha512:')) {
        current.sha512 = trimmed.replace(/^sha512:\s*/, '').replace(/^['"]|['"]$/g, '').trim()
      } else if (current && trimmed.startsWith('size:')) {
        current.size = Number(trimmed.replace(/^size:\s*/, '').trim())
      }
    }
  }
  return result
}

async function sha512Base64(file) {
  const hash = crypto.createHash('sha512')
  await new Promise((resolve, reject) => {
    const stream = fs.createReadStream(file)
    stream.on('error', reject)
    stream.on('data', (chunk) => hash.update(chunk))
    stream.on('end', resolve)
  })
  return hash.digest('base64')
}

async function fileSize(file) {
  const stat = await fsp.stat(file)
  return stat.size
}

function findExe(dir) {
  return fs.readdirSync(dir).find((name) => /^Nexus-Setup-.*-x64\.exe$/.test(name)) || null
}

async function verifyLocalArtifacts(version) {
  const ymlPath = path.join(RELEASE_DIR, 'latest.yml')
  if (!fs.existsSync(ymlPath)) fail(`latest.yml was not generated at ${ymlPath}`)
  const ymlText = await fsp.readFile(ymlPath, 'utf8')
  const parsed = parseLatestYml(ymlText)

  console.log('\nFeed check (local build):')
  console.log(`  latest.yml: ${ymlPath}`)
  console.log(`  version in latest.yml: ${parsed.version}`)
  if (parsed.version !== version) fail(`latest.yml version ${parsed.version} does not match package version ${version}`)
  if (parsed.files.length === 0) fail('latest.yml lists no files')

  const entry = parsed.files[0]
  const exeName = path.basename(entry.url)
  const exePath = path.join(RELEASE_DIR, exeName)
  if (!fs.existsSync(exePath)) fail(`installer named in latest.yml is missing: ${exePath}`)
  const blockmapPath = `${exePath}.blockmap`
  if (!fs.existsSync(blockmapPath)) fail(`installer blockmap is missing: ${blockmapPath}`)

  const size = await fileSize(exePath)
  const sha = await sha512Base64(exePath)
  console.log(`  installer: ${exeName}`)
  console.log(`  installer size: ${size} bytes`)
  console.log(`  latest.yml size: ${entry.size} bytes`)
  if (entry.size !== size) fail(`size mismatch: latest.yml says ${entry.size}, exe is ${size}`)
  if (parsed.sha512 !== sha) fail('top-level sha512 in latest.yml does not match the installer')
  if (entry.sha512 !== sha) fail('files[0].sha512 in latest.yml does not match the installer')
  if (parsed.path && parsed.path !== exeName) fail(`path in latest.yml (${parsed.path}) does not match ${exeName}`)
  console.log('  sha512 match: yes')
  console.log(`  blockmap: ${path.basename(blockmapPath)} (${await fileSize(blockmapPath)} bytes)`)
  console.log('  local feed check: PASS')

  return { ymlPath, ymlText, parsed, exeName, exePath, blockmapPath, size, sha }
}

function gitEnvWithToken(token) {
  const env = { ...process.env }
  if (token) {
    const auth = Buffer.from(`x-access-token:${token}`, 'utf8').toString('base64')
    env.GIT_CONFIG_COUNT = '1'
    env.GIT_CONFIG_KEY_0 = 'http.extraheader'
    env.GIT_CONFIG_VALUE_0 = `AUTHORIZATION: basic ${auth}`
  }
  return env
}

async function publishFeed({ version, artifacts, repo, branch }) {
  const token = process.env.GH_TOKEN || process.env.GITHUB_TOKEN || ''
  const work = await fsp.mkdtemp(path.join(os.tmpdir(), 'nexus-desktop-feed-'))
  const env = gitEnvWithToken(token)
  try {
    run('git', ['init', '-q'], { cwd: work, env })
    run('git', ['checkout', '-q', '--orphan', branch], { cwd: work, env })
    run('git', ['config', 'user.name', 'Nexus release'], { cwd: work, env })
    run('git', ['config', 'user.email', 'actions@users.noreply.github.com'], { cwd: work, env })

    const publishFiles = [artifacts.ymlPath, artifacts.exePath, artifacts.blockmapPath]
    for (const file of publishFiles) {
      await fsp.copyFile(file, path.join(work, path.basename(file)))
    }
    run('git', ['add', '-A'], { cwd: work, env })
    run('git', ['commit', '-q', '-m', `Publish Nexus desktop ${version} (${artifacts.exeName})`], { cwd: work, env })
    run('git', ['remote', 'add', 'origin', `https://github.com/${repo}.git`], { cwd: work, env })
    run('git', ['push', '--force', 'origin', `HEAD:refs/heads/${branch}`], { cwd: work, env })
  } finally {
    await fsp.rm(work, { recursive: true, force: true })
  }
}

async function fetchWithRetry(url, options, attempts = 12, delayMs = 8000) {
  let lastError = null
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      const response = await fetch(url, options)
      if (response.ok) return response
      lastError = new Error(`HTTP ${response.status}`)
    } catch (err) {
      lastError = err
    }
    if (attempt < attempts) await new Promise((resolve) => setTimeout(resolve, delayMs))
  }
  throw lastError || new Error('fetch failed')
}

async function verifyRemoteFeed({ baseUrl, version, artifacts }) {
  // raw.githubusercontent.com caches responses for about 5 minutes, so a fresh
  // publish can serve the previous latest.yml for a short while. Keep retrying
  // until the CDN serves the build we just pushed.
  const deadline = Date.now() + 8 * 60 * 1000
  let lastProblem = 'no attempt made'
  console.log('\nFeed check (published URLs):')
  while (Date.now() < deadline) {
    const cacheBust = Date.now()
    try {
      const ymlUrl = `${baseUrl}latest.yml?t=${cacheBust}`
      const ymlResponse = await fetchWithRetry(ymlUrl, { headers: { 'cache-control': 'no-cache' } }, 3, 5000)
      const remote = parseLatestYml(await ymlResponse.text())
      const entry = remote.files[0]
      if (remote.version !== version) {
        lastProblem = `published latest.yml is version ${remote.version}, expected ${version}`
      } else if (!entry || entry.sha512 !== artifacts.sha || entry.size !== artifacts.size) {
        lastProblem = 'published latest.yml sha512/size does not match the built installer'
      } else {
        const exeUrl = `${baseUrl}${encodeURIComponent(artifacts.exeName)}?t=${cacheBust}`
        const exeResponse = await fetchWithRetry(exeUrl, { method: 'HEAD' }, 3, 5000)
        const exeLength = Number(exeResponse.headers.get('content-length'))
        if (exeLength && exeLength !== artifacts.size) {
          lastProblem = `remote installer size ${exeLength} does not match built size ${artifacts.size}`
        } else {
          const blockmapUrl = `${baseUrl}${encodeURIComponent(path.basename(artifacts.blockmapPath))}?t=${cacheBust}`
          const blockmapResponse = await fetchWithRetry(blockmapUrl, { method: 'HEAD' }, 3, 5000)
          const blockmapLength = Number(blockmapResponse.headers.get('content-length'))
          const localBlockmapSize = await fileSize(artifacts.blockmapPath)
          if (blockmapLength && blockmapLength !== localBlockmapSize) {
            lastProblem = `remote blockmap size ${blockmapLength} does not match built size ${localBlockmapSize}`
          } else {
            console.log(`  ${ymlUrl} -> HTTP ${ymlResponse.status}, version ${remote.version}`)
            console.log(`  ${exeUrl} -> HTTP ${exeResponse.status}, ${exeLength} bytes`)
            console.log(`  ${blockmapUrl} -> HTTP ${blockmapResponse.status}, ${blockmapLength} bytes`)
            console.log('  published feed check: PASS')
            return
          }
        }
      }
    } catch (err) {
      lastProblem = err instanceof Error ? err.message : String(err)
    }
    console.log(`  waiting for raw.githubusercontent.com cache to refresh (${lastProblem})...`)
    await new Promise((resolve) => setTimeout(resolve, 10000))
  }
  fail(`published feed did not refresh in time: ${lastProblem}`)
}

async function main() {
  const options = parseArgs(process.argv.slice(2))
  const packagePath = path.join(DESKTOP_DIR, 'package.json')
  const lockPath = path.join(DESKTOP_DIR, 'package-lock.json')
  const pkg = await readJson(packagePath)
  const currentVersion = pkg.version

  let version = currentVersion
  if (options.version) {
    version = options.version
  } else if (!options.noBump) {
    version = bumpVersion(currentVersion, options.bump || 'patch')
  }

  if (!/^\d+\.\d+\.\d+$/.test(version)) fail(`invalid version: ${version}`)

  if (version !== currentVersion) {
    pkg.version = version
    await writeJson(packagePath, pkg)
    if (fs.existsSync(lockPath)) {
      const lock = await readJson(lockPath)
      if (lock.name === pkg.name) {
        lock.version = version
        if (lock.packages && lock.packages['']) lock.packages[''].version = version
        await writeJson(lockPath, lock)
      }
    }
    console.log(`Version bumped: ${currentVersion} -> ${version}`)
  } else {
    console.log(`Version unchanged: ${version}`)
  }

  if (!options.skipBuild) {
    console.log(`\nBuilding Windows NSIS installer for ${version}...`)
    const builderCli = path.join(DESKTOP_DIR, 'node_modules', 'electron-builder', 'out', 'cli', 'cli.js')
    if (!fs.existsSync(builderCli)) fail('electron-builder is not installed. Run `npm install` in desktop/ first.')
    run(process.execPath, [builderCli, '--win', '--publish', 'never'], {
      env: { ...process.env, CSC_IDENTITY_AUTO_DISCOVERY: 'false', NEXUS_RELEASE_VERSION: version },
    })
  }

  const artifacts = await verifyLocalArtifacts(version)

  if (options.buildOnly) {
    console.log('\n--build-only: skipping publish.')
    return
  }

  const feedUrl = `https://raw.githubusercontent.com/${options.repo}/${options.branch}/`
  console.log(`\nPublishing ${version} to ${options.repo} branch ${options.branch}...`)
  await publishFeed({ version, artifacts, repo: options.repo, branch: options.branch })

  if (!options.skipVerify) {
    await verifyRemoteFeed({ baseUrl: feedUrl, version, artifacts })
  }

  console.log(`\nReleased Nexus desktop ${version}.`)
  console.log(`Latest manifest: ${feedUrl}latest.yml`)
  console.log(`Download link: https://raw.githubusercontent.com/${options.repo}/${options.branch}/${encodeURIComponent(artifacts.exeName)}`)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
