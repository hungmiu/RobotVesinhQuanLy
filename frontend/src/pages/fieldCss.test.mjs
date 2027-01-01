import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const fieldStyles = readFileSync("src/app.css", "utf8");

test("shared styles reset the page box model and scope field controls", () => {
  expect(fieldStyles).toContain(".field-page");
  expect(fieldStyles).toMatch(/\.field-page,\s*\.field-page \*\s*\{/);
  expect(fieldStyles).toMatch(/\.field-page input,\s*\.field-page select\s*\{/);
});
