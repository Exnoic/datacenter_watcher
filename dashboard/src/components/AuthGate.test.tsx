import { render, screen } from "@testing-library/react";
import { jsonResponse } from "../test/fixtures";
import { AuthGate } from "./AuthGate";

const off = vi.fn();
vi.mock("../api", async (orig) => ({ ...(await orig<Record<string, unknown>>()), onUnauthorized: vi.fn(() => off) }));

it("unsubscribes its 401 listener on unmount", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ username: "admin" })));
  const { unmount } = render(<AuthGate>{(s) => <p>hi {s.username}</p>}</AuthGate>);
  expect(await screen.findByText("hi admin")).toBeInTheDocument();
  expect(off).not.toHaveBeenCalled();
  unmount();
  expect(off).toHaveBeenCalledTimes(1);
});
