import { readFileSync } from "node:fs";

import { expect, test } from "vitest";

test("shared app styles reset body margin and apply border-box sizing", () => {
  const styles = readFileSync("src/app.css", "utf8");

  expect(styles).toMatch(/body\s*\{\s*margin:\s*0\s*;/);
  expect(styles).toMatch(/\*,\s*\*::before,\s*\*::after\s*\{\s*box-sizing:\s*inherit\s*;/);
});
