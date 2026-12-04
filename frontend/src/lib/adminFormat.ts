/** Pure formatting helpers for the admin dashboard (unit tested). */

import type { AccountStatus } from "./auth.ts"

export function adminQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "" || value === "all") continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ""
}

const ACTION_LABELS: Record<string, string> = {
  "admin.bootstrap": "Admin account created (development)",
  "admin.create_cli": "Admin account created",
  "admin.login": "Admin signed in",
  "admin.password_changed": "Admin password changed",
  "admin.password_reset_cli": "Admin password reset",
  "registration.approved": "Registration approved",
  "registration.rejected": "Registration rejected",
  "user.deactivated": "Account deactivated",
  "user.reactivated": "Account reactivated",
}

export function auditActionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action
}

export function accountStatusVariant(status: AccountStatus): "success" | "warning" | "destructive" {
  if (status === "APPROVED") return "success"
  if (status === "PENDING") return "warning"
  return "destructive"
}
