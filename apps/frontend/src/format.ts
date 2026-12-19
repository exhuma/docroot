/**
 * Formatting of values shown to people.
 */

/**
 * Format an ISO 8601 timestamp as a date and time.
 *
 * Uses the browser's regional settings, not the UI language, so a
 * reader sees dates the way their system shows them.
 */
export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}
