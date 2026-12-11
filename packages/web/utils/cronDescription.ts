import cronstrue from 'cronstrue/i18n'

import type { CronSchedule } from '@core/sdk/client'

export const CRON_POSITIONS = ['minute', 'hour', 'day_of_month', 'month', 'day_of_week'] as const

export type CronPosition = (typeof CRON_POSITIONS)[number]

/** The five positions as one cron expression, `?` standing in for a blank one. */
export function cronExpression(cron: Pick<CronSchedule, CronPosition>): string {
  return CRON_POSITIONS.map(position => cron[position] || '?').join(' ')
}

/**
 * The cron in plain words, in the UI's language, or null when cronstrue cannot read it.
 *
 * cronstrue matches croniter where it matters: Sunday is 0, and a day of month and a day of week given together are
 * combined with OR. A null is shown as "not a valid schedule" rather than raised, since it is what the admin is typing.
 */
export function describeCron(cron: Pick<CronSchedule, CronPosition>, locale: string): string | null {
  try {
    return cronstrue.toString(cronExpression(cron), { locale, use24HourTimeFormat: true, throwExceptionOnParseError: true })
  }
  catch {
    return null
  }
}

/** A run time as the schedule means it: in the schedule's own timezone, in the UI's language. */
export function formatRunTime(date: Date, locale: string, timezone: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: timezone }).format(date)
}
