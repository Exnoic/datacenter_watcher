import { errorMessage, getJson, toMessage } from "./api";
import { jsonResponse } from "./test/fixtures";

describe("getJson", () => {
  it("returns the parsed body", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse([{ a: 1 }])));
    await expect(getJson("/x")).resolves.toEqual([{ a: 1 }]);
  });

  it("rejects with the url and status when the body has no message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("boom", { status: 502 })));
    await expect(getJson("/x")).rejects.toThrow("/x: HTTP 502");
  });

  it("prefers the API's own detail message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "BMC offline" }, 503)));
    await expect(getJson("/x")).rejects.toThrow("BMC offline");
  });
});

describe("errorMessage", () => {
  it("falls back from detail to error to status", async () => {
    expect(await errorMessage(jsonResponse({ error: "bad" }, 400))).toBe("bad");
    expect(await errorMessage(jsonResponse({ detail: 5 }, 400))).toBe("HTTP 400");
    expect(await errorMessage(jsonResponse({ detail: [{ msg: "too low" }, { msg: "bad zone" }, { x: 1 }] }, 422))).toBe("too low; bad zone");
    expect(await errorMessage(jsonResponse({ detail: [{ x: 1 }] }, 422))).toBe("HTTP 422");
    expect(await errorMessage(jsonResponse(null, 500))).toBe("HTTP 500");
  });
});

describe("toMessage", () => {
  it("handles Error and non-Error values", () => {
    expect(toMessage(new Error("x"))).toBe("x");
    expect(toMessage("plain")).toBe("plain");
  });
});
