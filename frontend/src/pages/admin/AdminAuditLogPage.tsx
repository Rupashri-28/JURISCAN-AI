import { useCallback, useState } from "react"

import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/common/States"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useAsync } from "@/hooks/useAsync"
import { auditActionLabel, listAuditLog } from "@/lib/admin"
import { formatDateTime } from "@/lib/format"

const PAGE_SIZE = 50

function detailText(details: Record<string, unknown> | null): string {
  if (!details) return ""
  return Object.entries(details)
    .map(([key, value]) => `${key.replace(/_/g, " ")}: ${String(value)}`)
    .join(" · ")
}

/** Append-only record of administrative actions, newest first. */
export function AdminAuditLogPage() {
  const [offset, setOffset] = useState(0)
  const loader = useCallback(() => listAuditLog(PAGE_SIZE, offset), [offset])
  const { state, refresh } = useAsync(loader)
  const total = state.data?.total ?? 0

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <PageHeader title="Audit log" description="Every administrative action, newest first." />

      {state.phase === "error" ? (
        <ErrorState description={state.error ?? undefined} onRetry={refresh} />
      ) : state.data === null ? (
        <LoadingSkeleton rows={6} />
      ) : state.data.items.length === 0 ? (
        <EmptyState title="No actions recorded yet" description="Approvals, rejections and account changes will appear here." />
      ) : (
        <Card>
          <CardContent className="overflow-x-auto p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>When</TableHead>
                  <TableHead>Action</TableHead>
                  <TableHead>By</TableHead>
                  <TableHead>Account</TableHead>
                  <TableHead>Details</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {state.data.items.map((entry) => (
                  <TableRow key={entry.id}>
                    <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{formatDateTime(entry.created_at)}</TableCell>
                    <TableCell className="font-medium">{auditActionLabel(entry.action)}</TableCell>
                    <TableCell>{entry.actor_username ?? "System"}</TableCell>
                    <TableCell className="text-sm">{entry.target_email ?? "—"}</TableCell>
                    <TableCell className="max-w-xs text-xs text-muted-foreground">{detailText(entry.details)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {total > PAGE_SIZE ? (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              Previous
            </Button>
            <Button variant="outline" size="sm" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>
              Next
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  )
}
