/** Password rules shared by the change-password and reset forms. They mirror
 * the backend's checks for faster feedback; the backend stays authoritative. */

export const MIN_PASSWORD_LENGTH = 8

/** `?notice=` value the sign-in pages turn into a confirmation message. */
export const PASSWORD_CHANGED_NOTICE = "password-changed"

const NOTICES: Record<string, string> = {
  [PASSWORD_CHANGED_NOTICE]: "Password changed. Sign in again with your new password.",
}

export function noticeFromQuery(value: string | null): string | null {
  return value ? (NOTICES[value] ?? null) : null
}

export function passwordProblem(next: string, confirm: string, current?: string): string | null {
  if (next.length < MIN_PASSWORD_LENGTH) {
    return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  }
  if (next !== confirm) return "The new passwords do not match."
  if (current !== undefined && next === current) {
    return "Choose a new password that differs from the current one."
  }
  return null
}

/** A reset code is exactly six digits; spaces are tolerated when pasted. */
export function normalizeResetCode(value: string): string {
  return value.replace(/\s+/g, "")
}

export function isValidResetCode(value: string): boolean {
  return /^\d{6}$/.test(normalizeResetCode(value))
}
