/** Money helpers. Amounts are stored as whole cents, never floats. */

export function formatCents(cents: number, currency = 'USD'): string {
  const amount = Number.isFinite(cents) ? cents / 100 : 0
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: currency || 'USD',
      maximumFractionDigits: 2,
    }).format(amount)
  } catch {
    return `${amount.toFixed(2)} ${currency || ''}`.trim()
  }
}

export function amountToCents(value: string): number | null {
  const cleaned = value.replace(/[^0-9.-]/g, '').trim()
  if (!cleaned) return null
  const parsed = Number(cleaned)
  if (!Number.isFinite(parsed) || parsed < 0) return null
  return Math.round(parsed * 100)
}
