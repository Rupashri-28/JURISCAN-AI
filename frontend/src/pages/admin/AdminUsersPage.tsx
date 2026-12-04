import { Search } from "lucide-react"
import type { FormEvent } from "react"
import { useCallback, useState } from "react"
import { useSearchParams } from "react-router-dom"

import { AdminActionDialog } from "@/components/admin/AdminActionDialog"
import type { AdminAction } from "@/components/admin/AdminActionDialog"
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/common/States"
import { PageHeader } from "@/components/layout/PageHeader"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useAsync } from "@/hooks/useAsync"
import { accountStatusVariant, listAdminUsers } from "@/lib/admin"
import type { AdminUserRow } from "@/lib/admin"
import { formatDate } from "@/lib/format"
import { ROLE_META, USER_ROLES, isUserRole } from "@/lib/roles"

const PAGE_SIZE = 25

/** Every registered account, with search, filters and (de)activation. */
export function AdminUsersPage() {
  const [params] = useSearchParams()
  const initialRole = params.get("role")
  const [role, setRole] = useState(isUserRole(initialRole) ? initialRole : "all")
  const [status, setStatus] = useState("all")
  const [active, setActive] = useState<"" | "true" | "false">("")
  const [searchInput, setSearchInput] = useState("")
  const [q, setQ] = useState("")
  const [offset, setOffset] = useState(0)
  const [pending, setPending] = useState<{ action: AdminAction; user: AdminUserRow } | null>(null)

  const loader = useCallback(
    () => listAdminUsers({ role, account_status: status, active, q, limit: PAGE_SIZE, offset }),
    [role, status, active, q, offset],
  )
  const { state, refresh } = useAsync(loader)

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setOffset(0)
    setQ(searchInput.trim())
  }

  const total = state.data?.total ?? 0

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <PageHeader title="Users" description="Every registered account on the platform." />

      <Card>
        <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <form className="flex flex-col gap-1.5 lg:col-span-1" onSubmit={search}>
            <Label htmlFor="admin-user-search">Search</Label>
            <div className="flex gap-2">
              <Input
                id="admin-user-search"
                placeholder="Name, email, organisation"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
              />
              <Button type="submit" variant="outline" size="icon" aria-label="Search">
                <Search className="size-4" aria-hidden="true" />
              </Button>
            </div>
          </form>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-user-role">Role</Label>
            <Select id="admin-user-role" value={role} onChange={(event) => { setOffset(0); setRole(event.target.value) }}>
              <option value="all">All roles</option>
              {USER_ROLES.map((value) => (
                <option key={value} value={value}>
                  {ROLE_META[value].label}
                </option>
              ))}
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-user-status">Approval</Label>
            <Select id="admin-user-status" value={status} onChange={(event) => { setOffset(0); setStatus(event.target.value) }}>
              <option value="all">Any status</option>
              <option value="PENDING">Pending</option>
              <option value="APPROVED">Approved</option>
              <option value="REJECTED">Rejected</option>
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-user-active">Account</Label>
            <Select
              id="admin-user-active"
              value={active}
              onChange={(event) => { setOffset(0); setActive(event.target.value as "" | "true" | "false") }}
            >
              <option value="">Active and deactivated</option>
              <option value="true">Active only</option>
              <option value="false">Deactivated only</option>
            </Select>
          </div>
        </CardContent>
      </Card>

      {state.phase === "error" ? (
        <ErrorState description={state.error ?? undefined} onRetry={refresh} />
      ) : state.data === null ? (
        <LoadingSkeleton rows={6} />
      ) : state.data.items.length === 0 ? (
        <EmptyState title="No users match" description="Try different filters or search terms." />
      ) : (
        <Card>
          <CardContent className="overflow-x-auto p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>User</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Approval</TableHead>
                  <TableHead>Account</TableHead>
                  <TableHead>Joined</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {state.data.items.map((user) => (
                  <TableRow key={user.id}>
                    <TableCell>
                      <div className="flex min-w-0 flex-col">
                        <span className="font-medium">{user.organization_name ?? user.full_name ?? user.username}</span>
                        <span className="truncate text-xs text-muted-foreground">{user.email}</span>
                      </div>
                    </TableCell>
                    <TableCell>
                      {ROLE_META[user.role]?.label ?? user.role}
                      {user.company_role ? (
                        <span className="block text-xs text-muted-foreground">{user.company_role.replace("_", " ").toLowerCase()}</span>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <Badge variant={accountStatusVariant(user.account_status)}>{user.account_status.toLowerCase()}</Badge>
                    </TableCell>
                    <TableCell>
                      <Badge variant={user.is_active ? "outline" : "destructive"}>
                        {user.is_active ? "Active" : "Deactivated"}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">{formatDate(user.created_at)}</TableCell>
                    <TableCell className="text-right">
                      {user.role === "admin" ? (
                        <span className="text-xs text-muted-foreground">Protected</span>
                      ) : user.is_active ? (
                        <Button size="sm" variant="destructive" onClick={() => setPending({ action: "deactivate", user })}>
                          Deactivate
                        </Button>
                      ) : (
                        <Button size="sm" variant="outline" onClick={() => setPending({ action: "reactivate", user })}>
                          Reactivate
                        </Button>
                      )}
                    </TableCell>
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

      <AdminActionDialog
        action={pending?.action ?? null}
        user={pending?.user ?? null}
        onClose={() => setPending(null)}
        onDone={() => refresh()}
      />
    </div>
  )
}
