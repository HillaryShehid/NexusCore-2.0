// Count the backend's API paths from the source at build time.
// Uses only Python's standard library, so no backend dependencies are needed.
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const WORKER_DIR = dirname(fileURLToPath(import.meta.url))
export const REPO_ROOT = resolve(WORKER_DIR, '..', '..')

function pythonCandidates(repoRoot) {
  const candidates = []
  if ((process.env.NEXUS_PYTHON ?? '').trim()) {
    candidates.push(process.env.NEXUS_PYTHON.trim())
  }
  const venv = join(repoRoot, 'backend', '.venv')
  candidates.push(
    join(venv, 'bin', 'python'),
    join(venv, 'Scripts', 'python.exe'),
    'python3',
    'python',
  )
  return candidates
}

/**
 * Read the backend route files and return the unique API path count.
 * Throws a clear error if no Python interpreter can run the counter.
 */
export function countBackendRoutes(repoRoot = REPO_ROOT) {
  const script = join(repoRoot, 'backend', 'scripts', 'api_route_count.py')
  if (!existsSync(script)) {
    throw new Error(`Backend route counter is missing: ${script}`)
  }
  const failures = []
  for (const candidate of pythonCandidates(repoRoot)) {
    try {
      if (candidate.includes(join(repoRoot, 'backend', '.venv')) && !existsSync(candidate)) {
        continue
      }
      const output = execFileSync(candidate, [script], {
        cwd: join(repoRoot, 'backend'),
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'pipe'],
      }).trim()
      const count = Number.parseInt(output, 10)
      if (Number.isFinite(count) && count > 0) return count
      failures.push(`${candidate}: unexpected output "${output}"`)
    } catch (error) {
      failures.push(`${candidate}: ${error.message.split('\n')[0]}`)
    }
  }
  throw new Error(
    `Could not count backend routes for the build (${failures.join('; ')}).`,
  )
}
