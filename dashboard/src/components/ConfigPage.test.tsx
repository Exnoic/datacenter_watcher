import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse, makeServer } from "../test/fixtures";
import { ConfigPage } from "./ConfigPage";

const tpl = { id: 5, name: "Ops", groups: [{ name: "dc-ops", role: "Operator" }] };
let submitted: unknown;

function stubApi() {
  submitted = undefined;
  vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => {
    if (url === "/api/servers") return Promise.resolve(jsonResponse([makeServer(), makeServer({ serial_number: "SN2", name: "db-1" })]));
    if (url === "/api/ad-templates") return Promise.resolve(jsonResponse([tpl]));
    if (url === "/api/credentials") return Promise.resolve(jsonResponse([{ id: 9, name: "ops-bmc", username: "root", created_at: "t" }]));
    if (url === "/api/credentials/generate-password") return Promise.resolve(jsonResponse({ password: "Gen#rated-Pw-123" }));
    if (url === "/api/config-jobs" && init?.method === "POST") {
      submitted = JSON.parse(init.body as string);
      return Promise.resolve(jsonResponse({ jobs: [{}] }, 202));
    }
    if (url === "/api/config-jobs") return Promise.resolve(jsonResponse([]));
    return Promise.reject(new Error(`unexpected ${url}`));
  }));
}

describe("ConfigPage", () => {
  beforeEach(stubApi);

  it("keeps submit disabled until servers, credentials and an action are chosen", async () => {
    render(<ConfigPage />);
    const submit = screen.getByRole("button", { name: "Apply configuration" });
    expect(submit).toBeDisabled();
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.type(screen.getByLabelText("Username"), "root");
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    expect(submit).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    expect(submit).toBeEnabled();
  });

  it("filters servers by name", async () => {
    render(<ConfigPage />);
    await screen.findByLabelText(/web-1/);
    await userEvent.type(screen.getByLabelText("Search servers by name"), "db");
    expect(screen.queryByLabelText(/web-1/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/db-1/)).toBeInTheDocument();
  });

  it("submits stored credentials with the template's groups", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.click(screen.getByLabelText(/db-1/));
    await userEvent.selectOptions(screen.getByLabelText("Credential source"), "stored");
    await userEvent.selectOptions(await screen.findByLabelText("Stored credential"), "9");
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    await userEvent.click(screen.getByRole("button", { name: "Apply configuration" }));
    expect(await screen.findByText("Submitted 1 job(s).")).toBeInTheDocument();
    expect(submitted).toEqual({ server_serials: ["SN1", "SN2"], credential: { credential_id: 9 }, ad_groups: tpl.groups });
  });

  it("generates a password into the field", async () => {
    render(<ConfigPage />);
    await userEvent.click(screen.getByRole("button", { name: "Generate strong password" }));
    expect(await screen.findByLabelText("Password")).toHaveValue("Gen#rated-Pw-123");
  });

  it("requires one server, valid values and confirmation for network changes", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.click(screen.getByLabelText(/db-1/));
    await userEvent.type(screen.getByLabelText("Username"), "root");
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    await userEvent.click(screen.getByLabelText(/Change IP/));
    expect(screen.getByText(/may need physical access/)).toBeInTheDocument();
    expect(screen.getByText("Select exactly one server to change its network settings.")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/db-1/));
    await userEvent.type(screen.getByLabelText("IP address"), "10.0.0.5");
    await userEvent.type(screen.getByLabelText("Gateway"), "10.0.9.1");
    await userEvent.type(screen.getByLabelText("Netmask"), "255.255.255.0");
    expect(screen.getByText("Gateway is not in the same subnet as the IP address.")).toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "Apply configuration" });
    expect(submit).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Gateway"));
    await userEvent.type(screen.getByLabelText("Gateway"), "10.0.0.1");
    expect(submit).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/I understand/));
    expect(submit).toBeEnabled();
    await userEvent.click(submit);
    await screen.findByText("Submitted 1 job(s).");
    expect(submitted).toEqual({
      server_serials: ["SN1"], credential: { username: "root", password: "pw" },
      network: { ip: "10.0.0.5", gateway: "10.0.0.1", netmask: "255.255.255.0" },
    });
  });
});
