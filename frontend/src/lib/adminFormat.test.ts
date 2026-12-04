import assert from "node:assert/strict"
import { test } from "node:test"

import { accountStatusVariant, adminQuery, auditActionLabel } from "./adminFormat.ts"

test("adminQuery drops empty and 'all' filters", () => {
  assert.equal(adminQuery({}), "")
  assert.equal(adminQuery({ role: "all", q: "", account_status: undefined }), "")
  assert.equal(adminQuery({ role: "lawyer", limit: 50, offset: 0 }), "?role=lawyer&limit=50&offset=0")
  assert.equal(adminQuery({ q: "a&b" }), "?q=a%26b")
})

test("audit actions and account statuses have readable labels", () => {
  assert.equal(auditActionLabel("registration.approved"), "Registration approved")
  assert.equal(auditActionLabel("user.deactivated"), "Account deactivated")
  assert.equal(auditActionLabel("custom.unknown"), "custom.unknown")
  assert.equal(accountStatusVariant("APPROVED"), "success")
  assert.equal(accountStatusVariant("PENDING"), "warning")
  assert.equal(accountStatusVariant("REJECTED"), "destructive")
})
