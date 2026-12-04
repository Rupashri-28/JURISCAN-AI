import type { FormEvent } from "react"
import { useState } from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ApiError } from "@/lib/api"
import { changePassword, useAuth } from "@/lib/auth"
import { MIN_PASSWORD_LENGTH, PASSWORD_CHANGED_NOTICE, passwordProblem } from "@/lib/passwords"

/**
 * Change the signed-in account's password. The backend revokes every session
 * (including this one), so on success the user signs in again with the new
 * password.
 */
export function ChangePasswordForm({ submitLabel = "Change password" }: { submitLabel?: string }) {
  const { user, endSession } = useAuth()
  const [current, setCurrent] = useState("")
  const [next, setNext] = useState("")
  const [confirm, setConfirm] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const problem = passwordProblem(next, confirm, current)
    if (problem) {
      setError(problem)
      return
    }
    setBusy(true)
    setError(null)
    try {
      await changePassword(current, next)
      const loginPath = user?.role === "admin" ? "/admin/login" : "/login"
      endSession()
      // A full navigation: an in-app one races the protected route's own
      // "signed out" redirect and lands on the wrong sign-in page.
      window.location.replace(`${loginPath}?notice=${PASSWORD_CHANGED_NOTICE}`)
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not change your password.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
      {error ? (
        <Alert variant="destructive">
          <AlertTitle>Password not changed</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="current-password">Current password</Label>
        <Input
          id="current-password"
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-password">New password</Label>
          <Input
            id="new-password"
            type="password"
            autoComplete="new-password"
            required
            minLength={MIN_PASSWORD_LENGTH}
            value={next}
            onChange={(event) => setNext(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="confirm-password">Confirm new password</Label>
          <Input
            id="confirm-password"
            type="password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        At least {MIN_PASSWORD_LENGTH} characters. Changing your password signs you out on every
        device.
      </p>
      <div>
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : submitLabel}
        </Button>
      </div>
    </form>
  )
}
