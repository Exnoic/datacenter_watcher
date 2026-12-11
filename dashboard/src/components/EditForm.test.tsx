import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EditForm } from "./EditForm";
import { jsonResponse } from "../test/fixtures";

const placement = { rack: 1, position: 0, zone: 2 };

function setup(onSaved = vi.fn()) {
  render(<EditForm url="/api/servers/SN1" nameField="name" name="web-1" placement={placement} onSaved={onSaved} />);
  return onSaved;
}

describe("EditForm", () => {
  it("shows the slot 1-based and PATCHes it 0-based with a trimmed name", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);
    const onSaved = setup();
    expect(screen.getByLabelText("Slot (U)")).toHaveValue(1);
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "  db-9  ");
    await userEvent.clear(screen.getByLabelText("Slot (U)"));
    await userEvent.type(screen.getByLabelText("Slot (U)"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/servers/SN1");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ name: "db-9", rack: 1, position: 4, zone: 2 });
    expect(onSaved).toHaveBeenCalledOnce();
  });

  it("uses the configured name field for sensors", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);
    render(<EditForm url="/api/sensors/S1" nameField="location" name="Front" placement={placement} onSaved={() => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const init = (fetchMock.mock.calls[0] as [string, RequestInit])[1];
    expect(JSON.parse(init.body as string)).toMatchObject({ location: "Front" });
  });

  it("shows validation messages from the API and does not report a save", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: [{ msg: "rack taken" }, { msg: "bad zone" }] }, 422)));
    const onSaved = setup();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("rack taken; bad zone")).toBeInTheDocument();
    expect(onSaved).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("disables Save while the request is in flight", async () => {
    let finish: (r: Response) => void = () => undefined;
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(new Promise<Response>((r) => { finish = r; })));
    setup();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    finish(jsonResponse({}));
    expect(await screen.findByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("reports network failures", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    setup();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("offline")).toBeInTheDocument();
  });
});
