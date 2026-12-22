import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import type { ReactNode } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { AuthContext, type AuthContextValue } from '../lib/auth'
import { resetLiteModeForTests, setLitePreference, syncLiteAccount } from '../lib/liteMode'
import { writeStored } from '../lib/storage'
import LiteModePanel from './LiteModePanel'
import LandingOrb from '../landing/LandingOrb'

function authValue(userId: string): AuthContextValue {
  return {
    session: {
      auth_required: true,
      local: false,
      setup_required: false,
      user: {
        id: userId,
        email: 'sam@example.com',
        display_name: 'Sam',
        local: false,
        is_admin: false,
      },
    },
    signOut: async () => undefined,
    updateName: async () => undefined,
    updatePersonality: async () => undefined,
    updateTimezone: async () => undefined,
    updateRole: async () => undefined,
    dismissRolePrompt: async () => undefined,
  }
}

function withAuth(node: ReactNode, userId = 'acct-1') {
  return render(
    <AuthContext.Provider value={authValue(userId)}>{node}</AuthContext.Provider>,
  )
}

afterEach(() => {
  writeStored('nexuscore.lite_mode_v1.acct-1', null)
  writeStored('nexuscore.lite_mode_v1', null)
  resetLiteModeForTests()
})

describe('Lite mode setting', () => {
  it('shows Auto, On and Off and saves the choice for the account', () => {
    syncLiteAccount('acct-1')
    withAuth(<LiteModePanel />)

    expect(screen.getByRole('heading', { name: 'Lite mode' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Auto' })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: 'On' }))

    expect(screen.getByRole('button', { name: 'On' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Lite mode is on.')
    expect(document.documentElement.getAttribute('data-lite')).toBe('true')
    expect(window.localStorage.getItem('nexuscore.lite_mode_v1.acct-1')).toBe('on')

    fireEvent.click(screen.getByRole('button', { name: 'Off' }))
    expect(document.documentElement.hasAttribute('data-lite')).toBe(false)
    expect(window.localStorage.getItem('nexuscore.lite_mode_v1.acct-1')).toBe('off')
  })

  it('keeps the hero orb in place in lite mode with the static SVG orb', () => {
    setLitePreference('on', 'acct-1')
    const hero = document.createElement('section')
    const { container } = withAuth(<LandingOrb heroRef={{ current: hero }} />)

    const orb = screen.getByRole('group', { name: /Nexus core orb/i })
    expect(orb).toHaveClass('nx-landing-orb')
    expect(orb.querySelector('[data-testid="landing-orb-core"]')).toHaveAttribute('data-lite', 'true')
    expect(screen.getByTestId('lite-orb')).toBeInTheDocument()
    expect(container.querySelector('.holo-core')).toBeNull()
  })
})

describe('lite mode stylesheet', () => {
  const css = readFileSync(resolve(process.cwd(), 'src/styles/28-lite-mode.css'), 'utf8')

  it('removes blur, animation and slow transitions only under data-lite', () => {
    expect(css).toContain('html[data-lite="true"]')
    expect(css).toContain('backdrop-filter: none !important')
    expect(css).toContain('-webkit-backdrop-filter: none !important')
    expect(css).toContain('animation: none !important')
    expect(css).toContain('transition-duration: 80ms !important')
    expect(css).toContain('--nx-blur-1: none')
    expect(css).toContain('--nx-blur-2: none')
  })

  it('is loaded after the normal theme so it wins in lite mode', () => {
    const index = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')
    expect(index.indexOf('28-lite-mode.css')).toBeGreaterThan(
      index.indexOf('25-rounded-refresh.css'),
    )
  })
})
