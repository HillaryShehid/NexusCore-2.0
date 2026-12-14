import { cleanup } from '@testing-library/react'
import '@testing-library/jest-dom/vitest'
import { afterEach } from 'vitest'
import { clearAuthToken } from '../lib/api'

afterEach(() => {
  cleanup()
  clearAuthToken()
})
