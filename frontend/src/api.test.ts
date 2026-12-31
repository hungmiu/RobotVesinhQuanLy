import { expect, test } from "vitest";

import { apiErrorFromResponse } from "./api";

test("parses structured field error codes from FastAPI detail bodies", () => {
  const error = apiErrorFromResponse(403, JSON.stringify({
    detail: { code: "qr_wrong_zone", message: "QR thuộc vùng khác." },
  }));

  expect(error.status).toBe(403);
  expect(error.code).toBe("qr_wrong_zone");
  expect(error.message).toBe("QR thuộc vùng khác.");
});
