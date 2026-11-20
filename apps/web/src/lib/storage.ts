// Storage that degrades safely: some browsers block localStorage entirely
// (private mode, hardened privacy settings), and tests run without it.
// The in-memory fallback keeps the current session working either way.

const memory = new Map<string, string>()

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
  const storage = browserStorage()
  if (storage) {
    try {
      return storage.getItem(key)
    } catch {
      return memory.get(key) ?? null
    }
  }
  return memory.get(key) ?? null
}

export function writeStored(key: string, value: string | null): void {
  if (value === null) {
    memory.delete(key)
  } else {
    memory.set(key, value)
  }

  const storage = browserStorage()
  if (!storage) {
    return
  }

  try {
    if (value === null) {
      storage.removeItem(key)
    } else {
      storage.setItem(key, value)
    }
  } catch {
    // The in-memory copy already holds the value for this session.
  }
}
