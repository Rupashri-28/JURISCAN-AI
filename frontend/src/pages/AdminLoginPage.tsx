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

const FIELD = "bg-background/60 border-white/10 focus-visible:border-primary"

/** Dedicated sign-in for the single platform administrator (username ADMIN). */
export function AdminLoginPage() {
  const { adminLogin } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const notice =
    (location.state as { notice?: string } | null)?.notice ?? noticeFromQuery(searchParams.get("notice"))

  const [username, setUsername] = useState("ADMIN")
  const [password, setPassword] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const admin = await adminLogin(username.trim(), password)
      navigate(admin.must_change_password ? "/account/change-password" : "/dashboard/admin", {
        replace: true,
      })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not sign you in.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Administrator sign-in"
      description="Platform administration for JurisScan-AI."
      footer={
        <Link className="font-medium text-primary hover:underline" to="/login">
          Back to the regular sign-in
        </Link>
      }
    >
      <Card className="surface-panel rounded-2xl border border-white/10 shadow-2xl backdrop-blur-xl">
        <CardContent className="pt-6">
          <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
            {notice ? (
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
              <Label htmlFor="admin-username">Username</Label>
              <Input
                id="admin-username"
                autoComplete="username"
                required
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                className={FIELD}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="admin-password">Password</Label>
              <Input
                id="admin-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className={FIELD}
              />
            </div>
            <Button type="submit" disabled={busy} className="btn-gold-primary h-10 w-full font-semibold">
              {busy ? "Signing in…" : "Sign in as administrator"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </AuthLayout>
  )
}
