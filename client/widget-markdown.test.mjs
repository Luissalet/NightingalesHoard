import { test } from "node:test";
import assert from "node:assert/strict";
import { widgetMarkdown } from "./src/widgetMarkdown.js";

test("widget Markdown represents markup and quote characters as text", () => {
  assert.deepEqual(widgetMarkdown('<b>"data"</b> **bold** *em*'), [
    { type: "text", text: '<b>"data"</b> ' }, { type: "strong", text: "bold" },
    { type: "text", text: " " }, { type: "em", text: "em" },
  ]);
});

test("widget Markdown links preserve web, local and fragment destinations", () => {
  for (const href of ["https://example.test/notes?a=1&b=2", "/data/#/charts", "#details"]) {
    assert.deepEqual(widgetMarkdown("[**label**](" + href + ")"), [{ type: "link", href, text: "**label**" }]);
  }
});

test("widget Markdown renders other schemes and ambiguous paths as text", () => {
  for (const href of ["mailto:test@example.test", "file:///test", "//example.test/path", "/\\example.test/path", " /data"]) {
    assert.deepEqual(widgetMarkdown("[label](" + href + ")"), [{ type: "text", text: "label" }]);
  }
  assert.deepEqual(widgetMarkdown("[chart](hoard://nightingale/chart/1)"), [
    { type: "text", text: "hoard://nightingale/chart/1" },
  ]);
});

test("widget Markdown keeps a web link with quotes or parentheses, encoded", () => {
  assert.deepEqual(widgetMarkdown('[a](https://example.test/Table_(data)?q="x"&y=<b>) end'), [
    { type: "link", text: "a", href: "https://example.test/Table_(data)?q=%22x%22&y=%3Cb%3E" }, { type: "text", text: " end" },
  ]);
  assert.deepEqual(widgetMarkdown('[a](javascript:alert("x"))'), [{ type: "text", text: "a" }]);
});
