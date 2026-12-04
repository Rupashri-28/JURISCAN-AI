import assert from "node:assert/strict"
import { test } from "node:test"

import { isValidResetCode, normalizeResetCode, passwordProblem } from "./passwords.ts"

test("passwordProblem enforces length, confirmation and change", () => {
  assert.match(passwordProblem("short", "short") ?? "", /at least 8/)
  assert.equal(passwordProblem("long-enough-1", "different-1"), "The new passwords do not match.")
  assert.match(passwordProblem("same-password", "same-password", "same-password") ?? "", /differs/)
  assert.equal(passwordProblem("new-password-1", "new-password-1", "old-password"), null)
  assert.equal(passwordProblem("new-password-1", "new-password-1"), null)
})

test("reset codes are exactly six digits, spaces tolerated", () => {
  assert.equal(normalizeResetCode(" 123 456 "), "123456")
  assert.equal(isValidResetCode("123 456"), true)
  assert.equal(isValidResetCode("12345"), false)
  assert.equal(isValidResetCode("12345a"), false)
  assert.equal(isValidResetCode("1234567"), false)
})

test("only known notices are shown on the sign-in pages", async () => {
  const { PASSWORD_CHANGED_NOTICE, noticeFromQuery } = await import("./passwords.ts")
  assert.match(noticeFromQuery(PASSWORD_CHANGED_NOTICE) ?? "", /Password changed/)
  assert.equal(noticeFromQuery("<script>alert(1)</script>"), null)
  assert.equal(noticeFromQuery(null), null)
})
