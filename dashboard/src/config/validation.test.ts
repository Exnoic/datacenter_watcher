import { isValidIp, isValidNetmask, validateNetwork } from "./validation";

describe("isValidNetmask", () => {
  it.each(["255.255.255.0", "255.255.254.0", "255.255.255.252", "128.0.0.0"])("accepts %s", (m) => {
    expect(isValidNetmask(m)).toBe(true);
  });
  it.each(["255.0.255.0", "0.0.0.0", "255.255.255.255", "255.255.255", "abc", "255.255.255.256"])("rejects %s", (m) => {
    expect(isValidNetmask(m)).toBe(false);
  });
});

describe("validateNetwork", () => {
  const ok = { ip: "10.0.0.5", gateway: "10.0.0.1", netmask: "255.255.255.0" };
  it("accepts consistent settings", () => { expect(validateNetwork(ok)).toEqual([]); });
  it("flags a gateway outside the subnet", () => {
    expect(validateNetwork({ ...ok, gateway: "10.0.1.1" })).toEqual(["Gateway is not in the same subnet as the IP address."]);
  });
  it("flags gateway equal to ip", () => {
    expect(validateNetwork({ ...ok, gateway: "10.0.0.5" })).toContain("Gateway must differ from the IP address.");
  });
  it("flags malformed values", () => {
    expect(validateNetwork({ ip: "10.0.0", gateway: "x", netmask: "1.2.3.4" })).toHaveLength(3);
  });
  it.each([
    ["network address", { ip: "10.0.0.0", gateway: "10.0.0.1" }, "IP address is the network address of the subnet."],
    ["broadcast address", { ip: "10.0.0.255", gateway: "10.0.0.1" }, "IP address is the broadcast address of the subnet."],
    ["gateway on broadcast", { ip: "10.0.0.5", gateway: "10.0.0.255" }, "Gateway is the broadcast address of the subnet."],
    ["gateway on network address", { ip: "10.0.0.5", gateway: "10.0.0.0" }, "Gateway is the network address of the subnet."],
  ])("rejects %s", (_n, v, msg) => {
    expect(validateNetwork({ ...ok, ...v })).toContain(msg);
  });
  it.each(["0.0.0.0", "127.0.0.1", "224.0.0.5", "255.255.255.254"])("rejects unusable address %s", (addr) => {
    expect(validateNetwork({ ip: addr, gateway: addr, netmask: "0.0.0.0" })).toContain("Netmask is not valid (e.g. 255.255.255.0).");
    expect(validateNetwork({ ip: addr, gateway: "10.0.0.1", netmask: "255.0.0.0" }).some((m) => m.startsWith("IP address must be"))).toBe(true);
    expect(validateNetwork({ ip: "10.0.0.5", gateway: addr, netmask: "255.0.0.0" }).some((m) => m.startsWith("Gateway must be"))).toBe(true);
  });
  it("rejects leading zeros (octal ambiguity)", () => {
    expect(validateNetwork({ ...ok, ip: "010.0.0.5" })).toContain("IP address is not a valid IPv4 address.");
    expect(isValidIp("10.00.0.5")).toBe(false);
    expect(isValidIp("10.0.0.5")).toBe(true);
  });
  it.each(["255.255.255.254", "255.255.255.255"])("rejects /31 and /32 netmask %s", (m) => {
    expect(validateNetwork({ ...ok, netmask: m }).length).toBeGreaterThan(0);
  });
  it("accepts /30", () => {
    expect(validateNetwork({ ip: "10.0.0.1", gateway: "10.0.0.2", netmask: "255.255.255.252" })).toEqual([]);
  });
  it("handles high-bit addresses", () => {
    expect(validateNetwork({ ip: "192.168.1.10", gateway: "192.168.1.1", netmask: "255.255.255.0" })).toEqual([]);
  });
});
