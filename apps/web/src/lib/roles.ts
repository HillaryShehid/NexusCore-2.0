export type AccountRole = 'builder' | 'caller' | 'both'

export type RoleOption = {
  id: AccountRole
  label: string
  summary: string
  detail: string
}

export const ACCOUNT_ROLES: readonly RoleOption[] = [
  {
    id: 'builder',
    label: 'Builder',
    summary: 'Coding and website work',
    detail: 'Starts with the coding and website model chains, plus the free keyless providers.',
  },
  {
    id: 'caller',
    label: 'Caller',
    summary: 'Fast chat, research and writing',
    detail: 'Starts with quick chat, research and writing model chains, plus the free keyless providers.',
  },
  {
    id: 'both',
    label: 'Both',
    summary: 'Owner and calls too',
    detail: 'Starts with both sets: coding, website, quick chat, research and writing.',
  },
]

export function roleLabel(role: string | null | undefined): string {
  return ACCOUNT_ROLES.find((item) => item.id === role)?.label ?? 'Not set'
}

export function roleOption(role: AccountRole): RoleOption {
  return ACCOUNT_ROLES.find((item) => item.id === role) ?? ACCOUNT_ROLES[0]
}
