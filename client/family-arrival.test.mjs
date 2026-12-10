import { test } from "node:test";
import assert from "node:assert/strict";
import { familyPath } from "./src/familyArrival.js";

test("resolved details keep the exact local address and mark family arrival", () => {
  assert.equal(familyPath("#/datasets/test"), "#/datasets/test?from=family");
  const term = "#/dashboards-code?view=semantic&model=warehouse&role=metric&name=stock";
  assert.equal(familyPath(term), term + "&from=family");
  assert.equal(familyPath("#/scenarios/fixture%201"), "#/scenarios/fixture%201?from=family");
});

test("other origins and non-detail routes never replace the location", () => {
  for (const path of [null, "https://example.test", "//example.test", "#/settings", "#/charts", "#/open?uri=x"]) {
    assert.equal(familyPath(path), null);
  }
});
