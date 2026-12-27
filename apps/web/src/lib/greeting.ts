/** One shared time-of-day greeting for every page. */
export const DEFAULT_GREETING_TIMEZONE = 'America/Toronto'

export function hourInZone(date: Date = new Date(), timeZone: string = DEFAULT_GREETING_TIMEZONE): number {
  const zone = timeZone.trim() || DEFAULT_GREETING_TIMEZONE
  try {
    const formatted = new Intl.DateTimeFormat('en-US', {
      hour: 'numeric',
      hour12: false,
      timeZone: zone,
    }).format(date)
    return Number(formatted) % 24
  } catch {
    return date.getHours()
  }
}

export function greetingWord(date: Date = new Date(), timeZone: string = DEFAULT_GREETING_TIMEZONE): string {
  const hour = hourInZone(date, timeZone)
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

export function greetingLine(
  date: Date = new Date(),
  timeZone: string = DEFAULT_GREETING_TIMEZONE,
  name?: string,
): string {
  const word = greetingWord(date, timeZone)
  const clean = name?.trim()
  return clean ? `${word}, ${clean}` : word
}
