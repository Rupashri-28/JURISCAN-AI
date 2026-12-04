/**
 * Workspace roles.
 *
 * The active role comes from the authenticated user and only shapes navigation
 * and layout. Every permission is enforced by the backend; nothing here grants
 * access on its own.
 */
export type UserRole = "individual" | "company" | "lawyer" | "admin"

export interface RoleMeta {
  id: UserRole
  label: string
  description: string
}

export const ROLE_META: Record<UserRole, RoleMeta> = {
  individual: {
    id: "individual",
    label: "Individual",
    description: "Personal contract review workspace for solo users.",
  },
  company: {
    id: "company",
    label: "Company",
    description: "Shared workspace for in-house legal and procurement teams.",
  },
  lawyer: {
    id: "lawyer",
    label: "Lawyer",
    description: "Client and case workspace for external counsel.",
  },
  admin: {
    id: "admin",
    label: "Admin",
    description: "Platform administration and governance workspace.",
  },
}

export const USER_ROLES: UserRole[] = ["individual", "company", "lawyer", "admin"]

export const DEFAULT_ROLE: UserRole = "individual"

export function isUserRole(value: string | null | undefined): value is UserRole {
  return value !== null && value !== undefined && value in ROLE_META
}

/**
 * Canonical dashboard URL for a workspace role. The client / company / lawyer
 * and admin dashboards are distinct, role-protected routes. Callers must only
 * pass a role sourced from the authenticated user.
 */
export function dashboardPathForRole(role: UserRole): string {
  switch (role) {
    case "company":
      return "/dashboard/company"
    case "lawyer":
      return "/dashboard/lawyer"
    case "admin":
      return "/dashboard/admin"
    default:
      return "/dashboard/client"
  }
}
