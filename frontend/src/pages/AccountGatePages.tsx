import { Clock3, KeyRound, LogOut, ShieldX } from "lucide-react"
import { Navigate } from "react-router-dom"

import { ChangePasswordForm } from "@/components/account/ChangePasswordForm"
import { AuthLayout } from "@/components/auth/AuthLayout"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { awaitingApproval, useAuth } from "@/lib/auth"
import { dashboardPathForRole } from "@/lib/roles"

/** Shown when an account holds a bootstrap password (the development ADMIN). */
export function ForcedPasswordChangePage() {
  const { user } = useAuth()
  if (user && !user.must_change_password) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />
  }
  return (
    <AuthLayout
      title="Set a new password"
      description="This account uses an initial password. Choose a new one to continue."
    >
      <Card className="surface-panel rounded-2xl border border-white/10 shadow-2xl backdrop-blur-xl">
        <CardContent className="flex flex-col gap-4 pt-6">
          <Alert variant="warning">
            <KeyRound className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <div>
              <AlertTitle>Password change required</AlertTitle>
              <AlertDescription>
                Nothing else is available until the initial password is replaced. You will sign in
                again afterwards.
              </AlertDescription>
            </div>
          </Alert>
          <ChangePasswordForm submitLabel="Set new password" />
        </CardContent>
      </Card>
    </AuthLayout>
  )
}

/** Shown to lawyer and company accounts an administrator has not approved. */
export function PendingApprovalPage() {
  const { user, logout } = useAuth()
  if (user && !awaitingApproval(user)) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />
  }
  const rejected = user?.account_status === "REJECTED"
  const kind = user?.role === "company" ? "company" : "lawyer"

  return (
    <AuthLayout
      title={rejected ? "Registration not approved" : "Waiting for approval"}
      description={
        rejected
          ? `A platform administrator did not approve this ${kind} account.`
          : `A platform administrator reviews every new ${kind} account before it can be used.`
      }
    >
      <Card className="surface-panel rounded-2xl border border-white/10 shadow-2xl backdrop-blur-xl">
        <CardContent className="flex flex-col gap-4 pt-6">
          <Alert variant={rejected ? "destructive" : "info"}>
            {rejected ? (
              <ShieldX className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            ) : (
              <Clock3 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            )}
            <div>
              <AlertTitle>{rejected ? "Not approved" : "Pending review"}</AlertTitle>
              <AlertDescription>
                {rejected
                  ? user?.account_review_note
                    ? `Reason: ${user.account_review_note}`
                    : "No reason was given."
                  : "You can sign in to check the status. Your workspace opens as soon as your registration is approved."}
              </AlertDescription>
            </div>
          </Alert>
          <p className="text-sm text-muted-foreground">
            Signed in as <span className="font-medium text-foreground">{user?.email}</span>.
          </p>
          <Button variant="outline" onClick={() => void logout()}>
            <LogOut className="size-4" aria-hidden="true" />
            Sign out
          </Button>
        </CardContent>
      </Card>
    </AuthLayout>
  )
}
