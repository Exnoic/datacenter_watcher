import { isValidNetmask, validateNetwork } from "./validation";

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
  it("handles high-bit addresses", () => {
    expect(validateNetwork({ ip: "192.168.1.10", gateway: "192.168.1.1", netmask: "255.255.255.0" })).toEqual([]);
  });
});
