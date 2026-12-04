import type { FormEvent } from "react"
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"

import { AuthLayout } from "@/components/auth/AuthLayout"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ApiError } from "@/lib/api"
import { confirmPasswordReset, requestPasswordReset } from "@/lib/auth"
import {
  MIN_PASSWORD_LENGTH,
  isValidResetCode,
  normalizeResetCode,
  passwordProblem,
} from "@/lib/passwords"

const FIELD = "bg-background/60 border-white/10 focus-visible:border-primary"

/** Two steps: request a 6-digit code by email, then set a new password. */
export function ForgotPasswordPage() {
  const navigate = useNavigate()
  const [step, setStep] = useState<"request" | "confirm">("request")
  const [email, setEmail] = useState("")
  const [code, setCode] = useState("")
  const [password, setPassword] = useState("")
  const [confirm, setConfirm] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)

  async function sendCode(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault()
    if (!email.trim()) {
      setError("Enter the email address you registered with.")
      return
    }
    setBusy(true)
    setError(null)
    try {
      setInfo(await requestPasswordReset(email.trim()))
      setStep("confirm")
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not request a reset code.")
    } finally {
      setBusy(false)
    }
  }

  async function resetPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!isValidResetCode(code)) {
      setError("Enter the 6-digit code from the email.")
      return
    }
    const problem = passwordProblem(password, confirm)
    if (problem) {
      setError(problem)
      return
    }
    setBusy(true)
    setError(null)
    try {
      await confirmPasswordReset(email.trim(), normalizeResetCode(code), password)
      navigate("/login", {
        replace: true,
        state: { notice: "Your password was reset. Sign in with your new password." },
      })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not reset your password.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      description={
        step === "request"
          ? "We'll email you a 6-digit code to set a new password."
          : "Enter the code from your email and choose a new password."
      }
      footer={
        <>
          Remembered it?{" "}
          <Link className="font-medium text-primary hover:underline" to="/login">
            Back to sign in
          </Link>
        </>
      }
    >
      <Card className="surface-panel rounded-2xl border border-white/10 shadow-2xl backdrop-blur-xl">
        <CardContent className="pt-6">
          {error ? (
            <Alert variant="destructive" className="mb-4">
              <AlertTitle>Something went wrong</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}

          {step === "request" ? (
            <form className="flex flex-col gap-4" onSubmit={sendCode} noValidate>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="reset-email">Email</Label>
                <Input
                  id="reset-email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  className={FIELD}
                />
              </div>
              <Button type="submit" disabled={busy} className="btn-gold-primary h-10 w-full font-semibold">
                {busy ? "Sending…" : "Send reset code"}
              </Button>
            </form>
          ) : (
            <form className="flex flex-col gap-4" onSubmit={resetPassword} noValidate>
              {info ? (
                <Alert variant="info">
                  <AlertDescription>
                    {info} The code expires in 15 minutes and can be used once.
                  </AlertDescription>
                </Alert>
              ) : null}
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="reset-code">6-digit code</Label>
                <Input
                  id="reset-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={7}
                  required
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                  className={FIELD}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="reset-password">New password</Label>
                <Input
                  id="reset-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={MIN_PASSWORD_LENGTH}
                  required
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className={FIELD}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="reset-confirm">Confirm new password</Label>
                <Input
                  id="reset-confirm"
                  type="password"
                  autoComplete="new-password"
                  required
                  value={confirm}
                  onChange={(event) => setConfirm(event.target.value)}
                  className={FIELD}
                />
              </div>
              <p className="text-xs text-muted-foreground">
                At least {MIN_PASSWORD_LENGTH} characters. Resetting signs you out on every device.
              </p>
              <Button type="submit" disabled={busy} className="btn-gold-primary h-10 w-full font-semibold">
                {busy ? "Saving…" : "Set new password"}
              </Button>
              <button
                type="button"
                className="text-sm text-muted-foreground hover:text-foreground hover:underline"
                disabled={busy}
                onClick={() => void sendCode()}
              >
                Didn&apos;t get a code? Send a new one
              </button>
            </form>
          )}
        </CardContent>
      </Card>
    </AuthLayout>
  )
}
