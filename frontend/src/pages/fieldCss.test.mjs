import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const fieldStyles = readFileSync("src/app.css", "utf8");

test("Field stylesheet keeps base styles scoped to its page", () => {
  expect(fieldStyles).toContain(".field-page");
  expect(fieldStyles).not.toMatch(/(^|})\s*(\*|body)\s*\{/m);
});
