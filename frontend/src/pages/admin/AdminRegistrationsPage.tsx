import { Building2, CheckCircle2, Gavel, XCircle } from "lucide-react"
import { useCallback, useState } from "react"

import { AdminActionDialog } from "@/components/admin/AdminActionDialog"
import type { AdminAction } from "@/components/admin/AdminActionDialog"
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/common/States"
import { PageHeader } from "@/components/layout/PageHeader"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Select } from "@/components/ui/select"
import { useAsync } from "@/hooks/useAsync"
import { accountStatusVariant, listRegistrations } from "@/lib/admin"
import type { AdminUserRow } from "@/lib/admin"
import { formatDateTime } from "@/lib/format"

function Detail({ label, value }: { label: string; value: string | number | null | undefined }) {
  return (
    <div className="flex flex-col">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-sm">{value === null || value === undefined || value === "" ? "Not provided" : value}</span>
    </div>
  )
}

/** Lawyer and company registration requests awaiting a decision. */
export function AdminRegistrationsPage() {
  const [status, setStatus] = useState("PENDING")
  const [role, setRole] = useState("all")
  const [pending, setPending] = useState<{ action: AdminAction; user: AdminUserRow } | null>(null)

  const loader = useCallback(
    () => listRegistrations({ role, account_status: status, limit: 100 }),
    [role, status],
  )
  const { state, refresh } = useAsync(loader)

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
      <PageHeader
        title="Registration requests"
        description="New lawyer and company accounts can only use their workspace once approved."
      />

      <Card>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="registration-status">Status</Label>
            <Select id="registration-status" value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="PENDING">Pending</option>
              <option value="APPROVED">Approved</option>
              <option value="REJECTED">Rejected</option>
              <option value="all">All requests</option>
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="registration-role">Type</Label>
            <Select id="registration-role" value={role} onChange={(event) => setRole(event.target.value)}>
              <option value="all">Lawyers and companies</option>
              <option value="lawyer">Lawyers</option>
              <option value="company">Companies</option>
            </Select>
          </div>
        </CardContent>
      </Card>

      {state.phase === "error" ? (
        <ErrorState description={state.error ?? undefined} onRetry={refresh} />
      ) : state.data === null ? (
        <LoadingSkeleton rows={4} />
      ) : state.data.items.length === 0 ? (
        <EmptyState
          title={status === "PENDING" ? "No pending requests" : "No requests match"}
          description={status === "PENDING" ? "New lawyer and company sign-ups will appear here." : "Try a different filter."}
        />
      ) : (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-muted-foreground">{state.data.total} request(s)</p>
          {state.data.items.map((user) => (
            <Card key={user.id}>
              <CardContent className="flex flex-col gap-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
                      {user.role === "company" ? <Building2 className="size-5" aria-hidden="true" /> : <Gavel className="size-5" aria-hidden="true" />}
                    </span>
                    <div className="flex min-w-0 flex-col">
                      <span className="font-medium">{user.organization_name ?? user.full_name ?? user.username}</span>
                      <span className="text-sm text-muted-foreground">{user.email}</span>
                      <span className="text-xs text-muted-foreground">
                        {user.role === "company" ? "Company" : "Lawyer"} · requested {formatDateTime(user.created_at)}
                      </span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={accountStatusVariant(user.account_status)}>{user.account_status.toLowerCase()}</Badge>
                    {!user.is_active ? <Badge variant="destructive">Deactivated</Badge> : null}
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {user.role === "lawyer" ? (
                    <>
                      <Detail label="Bar registration" value={user.bar_registration_number} />
                      <Detail label="Jurisdiction" value={user.jurisdiction} />
                      <Detail label="Experience" value={user.years_experience === null ? null : `${user.years_experience} years`} />
                      <Detail label="Practice areas" value={user.practice_areas.join(", ")} />
                    </>
                  ) : (
                    <>
                      <Detail label="Organisation" value={user.organization_name} />
                      <Detail label="Contact" value={user.full_name} />
                    </>
                  )}
                </div>

                {user.account_review_note ? (
                  <p className="rounded-lg border border-border p-3 text-sm text-muted-foreground">
                    Review note: {user.account_review_note}
                    {user.account_reviewed_at ? ` (${formatDateTime(user.account_reviewed_at)})` : ""}
                  </p>
                ) : null}

                <div className="flex flex-wrap justify-end gap-2">
                  {user.account_status !== "REJECTED" ? (
                    <Button variant="destructive" size="sm" onClick={() => setPending({ action: "reject", user })}>
                      <XCircle className="size-4" aria-hidden="true" />
                      Reject
                    </Button>
                  ) : null}
                  {user.account_status !== "APPROVED" ? (
                    <Button size="sm" onClick={() => setPending({ action: "approve", user })}>
                      <CheckCircle2 className="size-4" aria-hidden="true" />
                      Approve
                    </Button>
                  ) : null}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <AdminActionDialog
        action={pending?.action ?? null}
        user={pending?.user ?? null}
        onClose={() => setPending(null)}
        onDone={() => refresh()}
      />
    </div>
  )
}
