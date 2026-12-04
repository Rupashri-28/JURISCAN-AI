/**
 * Authentication client.
 *
 * This module owns the session token store, the auth API calls, the React
 * context and the `useAuth` hook. The role used to shape the UI always comes
 * from the authenticated user returned by the backend — never from a
 * URL parameter or client-side selection.
 */

import { createContext, useContext } from "react"

import { api, setAuthToken } from "@/lib/api"
import type { UserRole } from "@/lib/roles"

export type CompanyRole = "COMPANY_ADMIN" | "MANAGER" | "MEMBER" | "VIEWER"

/** Platform approval of self-registered lawyer and company accounts. */
export type AccountStatus = "PENDING" | "APPROVED" | "REJECTED"

export interface AuthUser {
  id: number
  email: string
  username: string
  full_name: string | null
  role: UserRole
  organization_name: string | null
  is_active: boolean
  company_id?: number | null
  company_role?: CompanyRole | null
  account_status: AccountStatus
  account_review_note?: string | null
  /** True for a bootstrap credential: only changing the password is allowed. */
  must_change_password: boolean
}

/** Lawyer/company accounts that an admin has not approved (or has rejected). */
export function awaitingApproval(user: AuthUser): boolean {
  return (user.role === "lawyer" || user.role === "company") && user.account_status !== "APPROVED"
}

/** Roles a visitor may self-register for. Admin is provisioned operationally. */
export const PUBLIC_ROLES: UserRole[] = ["individual", "company", "lawyer"]

export function isPublicRole(value: string | null | undefined): value is "individual" | "company" | "lawyer" {
  return value === "individual" || value === "company" || value === "lawyer"
}

export interface RegisterPayload {
  role: "individual" | "company" | "lawyer"
  email: string
  password: string
  full_name: string
  organization_name?: string
  bar_registration_number?: string
  jurisdiction?: string
  years_experience?: number
  practice_areas?: string[]
  languages?: string[]
  location?: string
  bio?: string
}

interface AuthResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: AuthUser
}

export async function registerAccount(payload: RegisterPayload): Promise<AuthUser> {
  const data = await api.post<AuthResponse>("/auth/register", payload)
  setAuthToken(data.access_token)
  return data.user
}

export async function loginAccount(email: string, password: string): Promise<AuthUser> {
  const data = await api.post<AuthResponse>("/auth/login", { email, password })
  setAuthToken(data.access_token)
  return data.user
}

export async function adminLoginAccount(username: string, password: string): Promise<AuthUser> {
  const data = await api.post<AuthResponse>("/auth/admin/login", { username, password })
  setAuthToken(data.access_token)
  return data.user
}

/** Ask for a one-time reset code by email. The response never reveals whether
 * the address is registered. */
export async function requestPasswordReset(email: string): Promise<string> {
  const data = await api.post<{ message: string }>("/auth/password-reset/request", { email })
  return data.message
}

export async function confirmPasswordReset(
  email: string,
  code: string,
  newPassword: string,
): Promise<void> {
  await api.post<void>("/auth/password-reset/confirm", {
    email,
    code,
    new_password: newPassword,
  })
}

/** Change the password. The backend revokes every session, including this one. */
export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await api.post<void>("/auth/change-password", {
    current_password: currentPassword,
    new_password: newPassword,
  })
}

export async function fetchCurrentUser(): Promise<AuthUser> {
  return api.get<AuthUser>("/auth/me")
}

/**
 * Revoke the current session server-side. Callers must still clear the local
 * token afterwards, but a client-only localStorage clear is never treated as a
 * logout by the backend.
 */
export async function logoutAccount(): Promise<void> {
  await api.post<void>("/auth/logout")
}

export interface AuthContextValue {
  user: AuthUser | null
  status: "loading" | "authenticated" | "anonymous"
  login: (email: string, password: string) => Promise<AuthUser>
  adminLogin: (username: string, password: string) => Promise<AuthUser>
  /** Drop the local session without calling the API (it is already revoked). */
  endSession: () => void
  register: (payload: RegisterPayload) => Promise<AuthUser>
  logout: () => Promise<void>
  /** Re-fetch the authenticated user (e.g. after a profile update). */
  refresh: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider")
  }
  return context
}
