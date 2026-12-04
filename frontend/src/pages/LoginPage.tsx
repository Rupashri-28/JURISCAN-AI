import type { FormEvent } from "react"
import { useState } from "react"
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom"

import { AuthLayout } from "@/components/auth/AuthLayout"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ApiError } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { noticeFromQuery } from "@/lib/passwords"
import { dashboardPathForRole } from "@/lib/roles"

export function LoginPage() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const routeState = location.state as { from?: string; notice?: string } | null
  const requested = routeState?.from
  const [searchParams] = useSearchParams()
  const notice = routeState?.notice ?? noticeFromQuery(searchParams.get("notice"))
  const redirectTo =
    requested && requested.startsWith("/dashboard") ? requested : null

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const current = await login(email.trim(), password)
      navigate(redirectTo ?? dashboardPathForRole(current.role), { replace: true })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not sign you in.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Welcome back"
      description="Sign in to your JurisScan-AI workspace."
      footer={
        <div className="flex flex-col gap-2">
          <span>
            New to JurisScan-AI?{" "}
            <Link className="font-medium text-primary hover:underline" to="/signup">
              Create an account
            </Link>
          </span>
          <Link className="text-xs text-muted-foreground hover:underline" to="/admin/login">
            Administrator sign-in
          </Link>
        </div>
      }
    >
      <Card className="surface-panel rounded-2xl border border-white/10 shadow-2xl backdrop-blur-xl">
        <CardContent className="pt-6">
          <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
            {notice && !error ? (
              <Alert variant="success">
                <AlertDescription>{notice}</AlertDescription>
              </Alert>
            ) : null}
            {error ? (
              <Alert variant="destructive">
                <AlertTitle>Sign-in failed</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            ) : null}

            <div className="flex flex-col gap-1.5">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                className="bg-background/60 border-white/10 focus-visible:border-primary"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <Label htmlFor="password">Password</Label>
                <Link className="text-xs font-medium text-primary hover:underline" to="/forgot-password">
                  Forgot password?
                </Link>
              </div>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="bg-background/60 border-white/10 focus-visible:border-primary"
              />
            </div>

            <Button type="submit" disabled={busy} className="btn-gold-primary h-10 w-full mt-2 font-semibold">
              {busy ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </AuthLayout>
  )
}
