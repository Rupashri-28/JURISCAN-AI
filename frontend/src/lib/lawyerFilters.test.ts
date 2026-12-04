import assert from "node:assert/strict"
import { test } from "node:test"

import {
  CONSULTATION_MODE_OPTIONS,
  buildLawyerSearch,
  consultationModeLabel,
  experienceLabel,
  initials,
} from "./lawyerFilters.ts"

test("buildLawyerSearch omits empty and sentinel filters", () => {
  assert.equal(buildLawyerSearch({}), "")
  assert.equal(
    buildLawyerSearch({ q: "  ", category: "all", consultation_mode: "all", min_experience: 0 }),
    "",
  )
})

test("buildLawyerSearch keeps real filters and trims input", () => {
  const search = buildLawyerSearch({
    q: "  property  ",
    category: "property",
    location: " Pune ",
    consultation_mode: "phone",
    min_experience: 5,
    limit: 20,
    offset: 40,
  })
  const params = new URLSearchParams(search)
  assert.equal(params.get("q"), "property")
  assert.equal(params.get("category"), "property")
  assert.equal(params.get("location"), "Pune")
  assert.equal(params.get("consultation_mode"), "phone")
  assert.equal(params.get("min_experience"), "5")
  assert.equal(params.has("verified_only"), false)
  assert.equal(params.get("limit"), "20")
  assert.equal(params.get("offset"), "40")
})

test("consultation labels are human readable", () => {
  assert.equal(consultationModeLabel("phone"), "Phone")
  // Video consultations were removed; the option list no longer offers them.
  assert.equal(CONSULTATION_MODE_OPTIONS.some((option) => option.value === "video"), false)
  assert.equal(consultationModeLabel("in-person"), "In person")
})

test("initials never fabricates a name and experienceLabel handles null", () => {
  assert.equal(initials(null), "?")
  assert.equal(initials("  "), "?")
  assert.equal(initials("Asha Rao"), "AR")
  assert.equal(experienceLabel(null), "Experience not stated")
  assert.equal(experienceLabel(1), "1 year experience")
  assert.equal(experienceLabel(6), "6 years experience")
})
