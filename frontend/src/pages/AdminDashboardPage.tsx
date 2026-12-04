import { Building2, Gavel, ScrollText, UserCheck, UserX, Users } from "lucide-react"
import { useCallback } from "react"
import { Link } from "react-router-dom"

import { ErrorState, LoadingSkeleton } from "@/components/common/States"
import { StatCard } from "@/components/dashboard/StatCard"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useAsync } from "@/hooks/useAsync"
import { auditActionLabel, getAdminOverview } from "@/lib/admin"
import { formatDateTime } from "@/lib/format"
import { ROLE_META, USER_ROLES } from "@/lib/roles"

/** Platform admin overview: live counts from the admin API only. */
export function AdminDashboardPage() {
  const loader = useCallback(() => getAdminOverview(), [])
  const { state, refresh } = useAsync(loader)

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <PageHeader
        title="Platform administration"
        description="Accounts, registration approvals and administrative activity."
        actions={
          <Button asChild>
            <Link to="/dashboard/admin/registrations">
              <UserCheck className="size-4" aria-hidden="true" />
              Review requests
            </Link>
          </Button>
        }
      />

      {state.phase === "error" ? (
        <ErrorState description={state.error ?? undefined} onRetry={refresh} />
      ) : state.data === null ? (
        <LoadingSkeleton rows={4} />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Registered users" value={state.data.users_total} icon={Users} hint={`${state.data.active_users} active`} />
            <StatCard
              label="Pending lawyers"
              value={state.data.pending_lawyers}
              icon={Gavel}
              tone={state.data.pending_lawyers > 0 ? "warning" : "default"}
            />
            <StatCard
              label="Pending companies"
              value={state.data.pending_companies}
              icon={Building2}
              tone={state.data.pending_companies > 0 ? "warning" : "default"}
            />
            <StatCard
              label="Deactivated accounts"
              value={state.data.inactive_users}
              icon={UserX}
              hint={`${state.data.rejected_registrations} rejected registrations`}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-[1fr_1.4fr]">
            <Card>
              <CardHeader>
                <CardTitle>Users by role</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col gap-2 text-sm">
                {USER_ROLES.map((role) => (
                  <Link
                    key={role}
                    to={`/dashboard/admin/users?role=${role}`}
                    className="flex items-center justify-between rounded-md px-2 py-1.5 hover:bg-muted/50"
                  >
                    <span>{ROLE_META[role].label}</span>
                    <span className="font-medium">{state.data!.users_by_role[role] ?? 0}</span>
                  </Link>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex-row items-center justify-between">
                <CardTitle>Recent administrative actions</CardTitle>
                <Button asChild variant="outline" size="sm">
                  <Link to="/dashboard/admin/audit">
                    <ScrollText className="size-4" aria-hidden="true" />
                    Audit log
                  </Link>
                </Button>
              </CardHeader>
              <CardContent>
                {state.data.recent_actions.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No administrative actions yet.</p>
                ) : (
                  <ul className="flex flex-col divide-y divide-border text-sm">
                    {state.data.recent_actions.map((entry) => (
                      <li key={entry.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                        <span>
                          <span className="font-medium">{auditActionLabel(entry.action)}</span>
                          {entry.target_email ? (
                            <span className="text-muted-foreground"> · {entry.target_email}</span>
                          ) : null}
                        </span>
                        <span className="text-xs text-muted-foreground">{formatDateTime(entry.created_at)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
