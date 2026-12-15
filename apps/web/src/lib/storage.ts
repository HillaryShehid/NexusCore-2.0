// Storage that degrades safely: some browsers block localStorage entirely
// (private mode, hardened privacy settings), and tests run without it.
// The in-memory fallback keeps the current session working either way.

const memory = new Map<string, string>()

// The public /demo route keeps its keys under this prefix so demo use can never
// read or overwrite the signed-in token or preferences on the same browser.
let storageScope: 'demo' | null = null

export function setStorageScope(scope: 'demo' | null): void {
  storageScope = scope
}

function storedKey(key: string): string {
  return storageScope === 'demo' ? `nexuscore.demo.${key}` : key
}

function browserStorage(): Storage | null {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage
    }
  } catch {
    // Accessing localStorage can throw when cookies/storage are disabled.
  }
  return null
}

export function readStored(key: string): string | null {
  const scoped = storedKey(key)
  const storage = browserStorage()
  if (storage) {
    try {
      return storage.getItem(scoped)
    } catch {
      return memory.get(scoped) ?? null
    }
  }
  return memory.get(scoped) ?? null
}

export function writeStored(key: string, value: string | null): void {
  const scoped = storedKey(key)
  if (value === null) {
    memory.delete(scoped)
  } else {
    memory.set(scoped, value)
  }

  const storage = browserStorage()
  if (!storage) {
    return
  }

  try {
    if (value === null) {
      storage.removeItem(scoped)
    } else {
      storage.setItem(scoped, value)
    }
  } catch {
    // The in-memory copy already holds the value for this session.
  }
}
