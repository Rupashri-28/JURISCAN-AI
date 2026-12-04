import { useState } from "react"

import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import {
  approveUser,
  deactivateUser,
  reactivateUser,
  rejectUser,
} from "@/lib/admin"
import type { AdminUserRow } from "@/lib/admin"
import { ApiError } from "@/lib/api"

export type AdminAction = "approve" | "reject" | "deactivate" | "reactivate"

const COPY: Record<AdminAction, { title: string; confirm: string; reason: "none" | "optional" | "required"; destructive: boolean }> = {
  approve: { title: "Approve registration", confirm: "Approve", reason: "optional", destructive: false },
  reject: { title: "Reject registration", confirm: "Reject", reason: "required", destructive: true },
  deactivate: { title: "Deactivate account", confirm: "Deactivate", reason: "optional", destructive: true },
  reactivate: { title: "Reactivate account", confirm: "Reactivate", reason: "none", destructive: false },
}

function describe(action: AdminAction, user: AdminUserRow): string {
  const who = user.organization_name ?? user.full_name ?? user.email
  switch (action) {
    case "approve":
      return `${who} will be able to use the ${user.role} workspace immediately.`
    case "reject":
      return `${who} will stay signed out of the ${user.role} workspace. They will see the reason you give.`
    case "deactivate":
      return `${who} will be signed out everywhere and cannot sign in until reactivated.`
    case "reactivate":
      return `${who} will be able to sign in again.`
  }
}

/** Confirms one admin action. Every action is recorded in the audit log. */
export function AdminActionDialog({
  action,
  user,
  onClose,
  onDone,
}: {
  action: AdminAction | null
  user: AdminUserRow | null
  onClose: () => void
  onDone: (updated: AdminUserRow) => void
}) {
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const open = action !== null && user !== null
  const copy = action ? COPY[action] : null

  function close() {
    setReason("")
    setError(null)
    onClose()
  }

  async function confirm() {
    if (!action || !user || !copy) return
    const trimmed = reason.trim()
    if (copy.reason === "required" && trimmed.length < 3) {
      setError("Give a reason of at least 3 characters.")
      return
    }
    setBusy(true)
    setError(null)
    try {
      const updated =
        action === "approve"
          ? await approveUser(user.id, trimmed || undefined)
          : action === "reject"
            ? await rejectUser(user.id, trimmed)
            : action === "deactivate"
              ? await deactivateUser(user.id, trimmed || undefined)
              : await reactivateUser(user.id)
      onDone(updated)
      close()
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The action failed.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent>
        {open && copy ? (
          <>
            <DialogHeader>
              <DialogTitle>{copy.title}</DialogTitle>
              <DialogDescription>{describe(action!, user!)}</DialogDescription>
            </DialogHeader>
            {copy.reason !== "none" ? (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="admin-action-reason">
                  {copy.reason === "required" ? "Reason (shown to the user)" : "Note (optional)"}
                </Label>
                <Textarea
                  id="admin-action-reason"
                  value={reason}
                  maxLength={1000}
                  onChange={(event) => setReason(event.target.value)}
                />
              </div>
            ) : null}
            {error ? (
              <Alert variant="destructive">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            ) : null}
            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline" disabled={busy}>
                  Cancel
                </Button>
              </DialogClose>
              <Button
                variant={copy.destructive ? "destructive" : "default"}
                disabled={busy}
                onClick={() => void confirm()}
              >
                {busy ? "Working…" : copy.confirm}
              </Button>
            </DialogFooter>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
