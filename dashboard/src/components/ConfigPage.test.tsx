import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse, makeServer } from "../test/fixtures";
import { ConfigPage } from "./ConfigPage";

const tpl = { id: 5, name: "Ops", groups: [{ name: "dc-ops", role: "Operator" }] };
let posts: unknown[];
let getJobsCalls: number;
let fetchMock: ReturnType<typeof vi.fn>;

function stubApi() {
  posts = [];
  getJobsCalls = 0;
  fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (url === "/api/servers") return Promise.resolve(jsonResponse([makeServer(), makeServer({ serial_number: "SN2", name: "db-1" })]));
    if (url === "/api/ad-templates") return Promise.resolve(jsonResponse([tpl]));
    if (url === "/api/credentials") return Promise.resolve(jsonResponse([{ id: 9, name: "ops-bmc", username: "root", created_at: "t" }]));
    if (url === "/api/config-jobs" && init?.method === "POST") {
      posts.push(JSON.parse(init.body as string));
      return Promise.resolve(jsonResponse({ jobs: [{}] }, 202));
    }
    if (url.startsWith("/api/config-jobs")) { getJobsCalls += 1; return Promise.resolve(jsonResponse([])); }
    return Promise.reject(new Error(`unexpected ${url}`));
  });
  vi.stubGlobal("fetch", fetchMock);
}

const apply = () => screen.getByRole("button", { name: "Apply configuration" });

async function fillLogin() {
  await userEvent.type(screen.getByLabelText("Username"), "root");
  await userEvent.type(screen.getByLabelText("Password"), "pw");
}

describe("ConfigPage", () => {
  beforeEach(stubApi);

  it("keeps submit disabled until servers, a login and an action are chosen", async () => {
    render(<ConfigPage />);
    expect(apply()).toBeDisabled();
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await fillLogin();
    expect(apply()).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    expect(apply()).toBeEnabled();
  });

  it("filters servers by name but always lists every selected server", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.type(screen.getByLabelText("Search servers by name"), "db");
    expect(screen.queryByLabelText(/web-1/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/db-1/));
    expect(screen.getByText("Selected: web-1, db-1")).toBeInTheDocument();
    await fillLogin();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    await userEvent.click(apply());
    await screen.findByText("Submitted 1 job.");
    expect(posts).toEqual([{ server_serials: ["SN1", "SN2"], credential: { username: "root", password: "pw" }, ad_groups: tpl.groups }]);
  });

  it("submits a stored credential and never touches the credential store", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.selectOptions(screen.getByLabelText("Credential source"), "stored");
    await userEvent.selectOptions(await screen.findByLabelText("Stored credential"), "9");
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    await userEvent.click(apply());
    await screen.findByText("Submitted 1 job.");
    expect(posts).toEqual([{ server_serials: ["SN1"], credential: { credential_id: 9 }, ad_groups: tpl.groups }]);
    expect(fetchMock.mock.calls.filter(([u, i]) => u === "/api/credentials" && (i as RequestInit | undefined)?.method === "POST")).toHaveLength(0);
  });

  it("clears the typed password and reloads jobs after submitting, and can submit again", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await fillLogin();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    const before = getJobsCalls;
    await userEvent.click(apply());
    await screen.findByText("Submitted 1 job.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(getJobsCalls).toBeGreaterThan(before);
    await userEvent.type(screen.getByLabelText("Password"), "pw2");
    await userEvent.click(apply());
    await vi.waitFor(() => { expect(posts).toHaveLength(2); });
  });

  it("shows submit errors and keeps the password", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await fillLogin();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) =>
      url === "/api/config-jobs" && init?.method === "POST" ? Promise.resolve(jsonResponse({ detail: "busy" }, 409)) : Promise.resolve(jsonResponse([]))));
    await userEvent.click(apply());
    expect(await screen.findByText("busy")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveValue("pw");
  });

  it("requires one server, valid values and a confirmation that resets when inputs change", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await userEvent.click(screen.getByLabelText(/db-1/));
    await fillLogin();
    await userEvent.click(screen.getByLabelText(/Change IP/));
    expect(screen.getByText(/may need physical access/)).toBeInTheDocument();
    expect(screen.getByText("Select exactly one server to change its network settings.")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/db-1/));
    await userEvent.type(screen.getByLabelText("IP address"), "10.0.0.5");
    await userEvent.type(screen.getByLabelText("Gateway"), "10.0.9.1");
    await userEvent.type(screen.getByLabelText("Netmask"), "255.255.255.0");
    expect(screen.getByText("Gateway is not in the same subnet as the IP address.")).toBeInTheDocument();
    expect(apply()).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Gateway"));
    await userEvent.type(screen.getByLabelText("Gateway"), "10.0.0.1");
    expect(apply()).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/I understand/));
    expect(apply()).toBeEnabled();

    await userEvent.type(screen.getByLabelText("IP address"), "0");
    expect(apply()).toBeDisabled();
    expect(screen.getByLabelText(/I understand/)).not.toBeChecked();
    await userEvent.click(screen.getByLabelText(/I understand/));
    expect(apply()).toBeEnabled();

    await userEvent.click(screen.getByLabelText(/db-1/));
    expect(screen.getByText("Select exactly one server to change its network settings.")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/web-1/));
    expect(screen.getByLabelText(/I understand/)).not.toBeChecked();
    expect(apply()).toBeDisabled();
  });

  it("submits network settings for a single server", async () => {
    render(<ConfigPage />);
    await userEvent.click(await screen.findByLabelText(/web-1/));
    await fillLogin();
    await userEvent.click(screen.getByLabelText(/Change IP/));
    await userEvent.type(screen.getByLabelText("IP address"), "10.0.0.5");
    await userEvent.type(screen.getByLabelText("Gateway"), "10.0.0.1");
    await userEvent.type(screen.getByLabelText("Netmask"), "255.255.255.0");
    await userEvent.click(screen.getByLabelText(/I understand/));
    await userEvent.click(apply());
    await screen.findByText("Submitted 1 job.");
    expect(posts).toEqual([{
      server_serials: ["SN1"], credential: { username: "root", password: "pw" },
      network: { ip: "10.0.0.5", gateway: "10.0.0.1", netmask: "255.255.255.0" },
    }]);
  });
});
