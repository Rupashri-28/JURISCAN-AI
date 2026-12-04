import type { ReactNode } from "react"
import { Navigate, useLocation } from "react-router-dom"

import { Spinner } from "@/components/ui/spinner"
import { awaitingApproval, useAuth } from "@/lib/auth"
import { dashboardPathForRole } from "@/lib/roles"
import type { UserRole } from "@/lib/roles"

function FullPageLoader() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center gap-2 text-sm text-muted-foreground">
      <Spinner />
      Checking your session…
    </div>
  )
}

/**
 * Blocks anonymous visitors, sending them to sign in first. Signed-in accounts
 * that must change a bootstrap password, or lawyer/company accounts awaiting
 * (or refused) approval, are sent to the matching account screen; the backend
 * rejects their feature requests regardless.
 */
export function RequireAuth({
  children,
  allowRestricted = false,
}: {
  children: ReactNode
  /** For the account screens themselves, which restricted users must reach. */
  allowRestricted?: boolean
}) {
  const { status, user } = useAuth()
  const location = useLocation()

  if (status === "loading") {
    return <FullPageLoader />
  }
  if (status !== "authenticated" || !user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }
  if (!allowRestricted) {
    if (user.must_change_password) {
      return <Navigate to="/account/change-password" replace />
    }
    if (awaitingApproval(user)) {
      return <Navigate to="/account/pending" replace />
    }
  }
  return <>{children}</>
}

/** Keeps signed-in users out of the login/sign-up pages. */
export function RedirectIfAuthenticated({ children }: { children: ReactNode }) {
  const { status, user } = useAuth()

  if (status === "loading") {
    return <FullPageLoader />
  }
  if (status === "authenticated" && user) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />
  }
  return <>{children}</>
}

/**
 * Restricts a route to specific roles, redirecting other signed-in users to
 * their own dashboard. This is presentation-level defence; the backend still
 * enforces authorization against the authenticated role.
 */
export function RequireRole({ roles, children }: { roles: UserRole[]; children: ReactNode }) {
  const { user } = useAuth()

  if (!user) {
    return <Navigate to="/login" replace />
  }
  if (!roles.includes(user.role)) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />
  }
  return <>{children}</>
}
