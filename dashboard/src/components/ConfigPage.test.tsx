import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { jsonResponse } from "../test/fixtures";
import { ConfigPage } from "./ConfigPage";

const tpl = { id: 5, name: "Ops", groups: [{ name: "dc-ops", role: "Operator" }] };
const settings = {
  default_temp_threshold: 32, temperature_enabled: true, airflow_enabled: true, airflow_rise_delta: 3, temp_clear_margin: 1,
  limits: { temp_threshold: [10, 60], airflow_rise_delta: [0.5, 20], temp_clear_margin: [0, 10] },
};
let posts: unknown[];
let searches: string[];
let getJobsCalls: number;
let fetchMock: ReturnType<typeof vi.fn>;

function stubApi() {
  posts = [];
  searches = [];
  getJobsCalls = 0;
  fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith("/api/config/servers?")) {
      const q = new URL(url, "http://x").searchParams.get("q") ?? "";
      searches.push(q);
      const all = [{ serial_number: "SN1", name: "web-1", ip: "10.0.0.1" }, { serial_number: "SN2", name: "db-1", ip: "10.0.0.2" }];
      return Promise.resolve(jsonResponse({ items: all.filter((s) => s.name.includes(q) || s.ip.includes(q)), has_more: q === "more" }));
    }
    if (url === "/api/sensors") return Promise.resolve(jsonResponse([]));
    if (url === "/api/settings") return Promise.resolve(jsonResponse(settings));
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

/** Search for a server by name and tick it; the debounce means the hit appears after a short wait. */
async function pick(name: string) {
  const box = screen.getByLabelText("Search servers by name, IP or serial");
  await userEvent.clear(box);
  await userEvent.type(box, name);
  await userEvent.click(await screen.findByLabelText(new RegExp(name)));
}

async function fillLogin() {
  await userEvent.type(screen.getByLabelText("Username"), "root");
  await userEvent.type(screen.getByLabelText("Password"), "pw");
}

describe("ConfigPage", () => {
  beforeEach(stubApi);

  it("keeps submit disabled until servers, a login and an action are chosen", async () => {
    render(<ConfigPage />);
    expect(apply()).toBeDisabled();
    await pick("web-1");
    await fillLogin();
    expect(apply()).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    expect(apply()).toBeEnabled();
  });

  it("loads nothing until you search, then queries the server and keeps selections visible", async () => {
    render(<ConfigPage />);
    expect(screen.getAllByText("Type to search servers.")[0]).toBeInTheDocument();
    expect(searches).toEqual([]);
    await pick("web-1");
    await pick("db-1");
    expect(searches).toEqual(["web-1", "db-1"]);
    expect(screen.getByRole("list", { name: "Selected servers" })).toHaveTextContent(/web-1.*db-1/);
    expect(screen.getByLabelText(/web-1/)).toBeChecked();
    await fillLogin();
    await userEvent.selectOptions(screen.getByLabelText("AD group template"), "Ops");
    await userEvent.click(apply());
    await screen.findByText("Submitted 1 job.");
    expect(posts).toEqual([{ server_serials: ["SN1", "SN2"], credential: { username: "root", password: "pw" }, ad_groups: tpl.groups }]);
  });

  it("debounces typing into one request and flags truncated results", async () => {
    render(<ConfigPage />);
    await userEvent.type(screen.getByLabelText("Search servers by name, IP or serial"), "more");
    await screen.findByText(/More servers match/);
    expect(searches).toEqual(["more"]);
  });

  it("shows when nothing matches", async () => {
    render(<ConfigPage />);
    await userEvent.type(screen.getByLabelText("Search servers by name, IP or serial"), "zzz");
    expect(await screen.findByText("No servers match.")).toBeInTheDocument();
  });

  it("submits a stored credential and never touches the credential store", async () => {
    render(<ConfigPage />);
    await pick("web-1");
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
    await pick("web-1");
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
    await pick("web-1");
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
    await pick("web-1");
    await pick("db-1");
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
    await pick("web-1");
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
