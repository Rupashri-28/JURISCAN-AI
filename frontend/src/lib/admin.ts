/**
 * Platform admin API client. Every endpoint is enforced as admin-only by the
 * backend; the UI only decides what to show.
 */

import { adminQuery as query } from "@/lib/adminFormat"
import { api } from "@/lib/api"
import type { AccountStatus } from "@/lib/auth"
import type { UserRole } from "@/lib/roles"

export interface AdminUserRow {
  id: number
  email: string
  username: string
  full_name: string | null
  role: UserRole
  organization_name: string | null
  is_active: boolean
  account_status: AccountStatus
  account_review_note: string | null
  account_reviewed_at: string | null
  company_id: number | null
  company_role: string | null
  created_at: string
  bar_registration_number: string | null
  jurisdiction: string | null
  years_experience: number | null
  practice_areas: string[]
}

export interface AdminUserList {
  items: AdminUserRow[]
  total: number
}

export interface AdminAuditEntry {
  id: number
  action: string
  actor_user_id: number | null
  actor_username: string | null
  target_user_id: number | null
  target_email: string | null
  details: Record<string, unknown> | null
  created_at: string
}

export interface AdminOverview {
  users_total: number
  users_by_role: Record<UserRole, number>
  active_users: number
  inactive_users: number
  pending_lawyers: number
  pending_companies: number
  rejected_registrations: number
  recent_actions: AdminAuditEntry[]
}

export interface AdminUserQuery {
  role?: string
  account_status?: string
  active?: "true" | "false" | ""
  q?: string
  limit?: number
  offset?: number
}

export function getAdminOverview(): Promise<AdminOverview> {
  return api.get<AdminOverview>("/admin/overview")
}

export function listAdminUsers(params: AdminUserQuery): Promise<AdminUserList> {
  return api.get<AdminUserList>(`/admin/users${query({ ...params })}`)
}

export function listRegistrations(params: {
  role?: string
  account_status?: string
  limit?: number
  offset?: number
}): Promise<AdminUserList> {
  // The backend defaults to PENDING; "all" must be sent explicitly.
  const status = params.account_status === "all" ? "ALL" : params.account_status
  return api.get<AdminUserList>(
    `/admin/registrations${query({ ...params, account_status: status })}`,
  )
}

export function approveUser(id: number, reason?: string): Promise<AdminUserRow> {
  return api.post<AdminUserRow>(`/admin/users/${id}/approve`, reason ? { reason } : undefined)
}

export function rejectUser(id: number, reason: string): Promise<AdminUserRow> {
  return api.post<AdminUserRow>(`/admin/users/${id}/reject`, { reason })
}

export function deactivateUser(id: number, reason?: string): Promise<AdminUserRow> {
  return api.post<AdminUserRow>(`/admin/users/${id}/deactivate`, reason ? { reason } : undefined)
}

export function reactivateUser(id: number): Promise<AdminUserRow> {
  return api.post<AdminUserRow>(`/admin/users/${id}/reactivate`)
}

export function listAuditLog(limit = 50, offset = 0): Promise<{ items: AdminAuditEntry[]; total: number }> {
  return api.get(`/admin/audit-log${query({ limit, offset })}`)
}

export { accountStatusVariant, auditActionLabel } from "@/lib/adminFormat"
