import { describe, expect, it } from 'vitest'
import { urlBase64ToUint8Array } from './push'

describe('push helpers', () => {
  it('decodes a base64url VAPID key without padding', () => {
    expect(Array.from(urlBase64ToUint8Array('AQID-_8'))).toEqual([1, 2, 3, 251, 255])
  })
})
