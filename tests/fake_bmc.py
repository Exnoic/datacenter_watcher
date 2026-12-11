"""A writable fake BMC for config tests: "dell" (iDRAC9: network via Attributes),
"dell10" (iDRAC10: standard EthernetInterface) and "hpe" (iLO).

It answers only on its current IP (loopback aliases 127.0.0.x), so a network PATCH
makes the old address go dark like a real BMC.
"""

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

R = "/redfish/v1"


class FakeBmc:
    def __init__(self, flavour: str = "dell", ip: str = "127.0.0.1", auth=("admin", "pw")):
        self.flavour = flavour
        self.ip = ip
        self.auth = auth
        self.mappings: list = []
        self.attributes: dict = {}
        self.nic = {
            "@odata.id": f"{R}/Managers/1/EthernetInterfaces/1",
            "IPv4Addresses": [{"Address": ip, "SubnetMask": "255.255.255.0", "Gateway": "127.0.0.254"}],
            "DHCPv4": {"DHCPEnabled": True},
        }
        self.nic["IPv4StaticAddresses"] = []
        self.patches: list = []
        self.reject_patch = False
        self.fail_verify = False  # new address never comes up

    def attribute_view(self):
        view = dict(self.attributes)
        if self.flavour == "dell":
            n = self.nic["IPv4Addresses"][0]
            view.update({"IPv4.1.Address": n["Address"], "IPv4.1.Netmask": n["SubnetMask"],
                         "IPv4.1.Gateway": n["Gateway"]})
        return view

    def account(self):
        doc = {"@odata.id": f"{R}/AccountService"}
        if self.flavour == "hpe":
            doc["ActiveDirectory"] = {"RemoteRoleMapping": self.mappings}
        return doc

    def get(self, path: str):
        root = {
            "Systems": {"@odata.id": f"{R}/Systems"},
            "AccountService": {"@odata.id": f"{R}/AccountService"},
            "Oem": {"Hpe": {}} if self.flavour == "hpe" else {"Dell": {}},
        }
        docs = {
            R: root,
            f"{R}/AccountService": self.account(),
            f"{R}/Managers": {"Members": [{"@odata.id": f"{R}/Managers/1"}]},
            f"{R}/Managers/1": {"EthernetInterfaces": {"@odata.id": f"{R}/Managers/1/EthernetInterfaces"}},
            f"{R}/Managers/1/EthernetInterfaces": {"Members": [{"@odata.id": self.nic["@odata.id"]}]},
            self.nic["@odata.id"]: self.nic,
            f"{R}/Managers/1/Attributes": {"Attributes": self.attribute_view()},
        }
        return docs.get(path.rstrip("/"))

    def patch(self, path: str, body: dict):
        self.patches.append((path, body))
        if self.reject_patch:
            return 400
        if path == f"{R}/AccountService":
            self.mappings[:] = body["ActiveDirectory"]["RemoteRoleMapping"]
        elif path == f"{R}/Managers/1/Attributes":
            attrs = dict(body["Attributes"])
            if "IPv4.1.Address" in attrs:
                self.nic["IPv4Addresses"] = [{"Address": attrs.pop("IPv4.1.Address"),
                                              "SubnetMask": attrs.pop("IPv4.1.Netmask"),
                                              "Gateway": attrs.pop("IPv4.1.Gateway")}]
                self.nic["DHCPv4"] = {"DHCPEnabled": attrs.pop("IPv4.1.DHCPEnable") == "Enabled"}
                self.ip = self.nic["IPv4Addresses"][0]["Address"] if not self.fail_verify else "127.255.255.254"
            self.attributes.update(attrs)
        elif path == self.nic["@odata.id"]:
            self.nic["DHCPv4"] = body["DHCPv4"]
            entries = body["IPv4StaticAddresses"]
            self.nic["IPv4Addresses"] = entries
            self.nic["IPv4StaticAddresses"] = entries
            if not self.fail_verify:
                self.ip = entries[0]["Address"]
            else:
                self.ip = "127.255.255.254"
        else:
            return 404
        return 200


def serve(bmc: FakeBmc):
    expected = "Basic " + base64.b64encode(":".join(bmc.auth).encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, doc=None):
            data = json.dumps(doc or {}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _gate(self) -> bool:
            if self.connection.getsockname()[0] != bmc.ip:
                self.close_connection = True  # dark: this address no longer belongs to the BMC
                self.connection.close()
                return False
            if self.path.endswith("/Sessions"):
                self._send(405)  # force the client to fall back to basic auth
                return False
            if self.headers.get("Authorization") != expected:
                self._send(401)
                return False
            return True

        def do_GET(self):
            if self._gate():
                doc = bmc.get(self.path)
                self._send(200 if doc is not None else 404, doc)

        def do_PATCH(self):
            if self._gate():
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self._send(bmc.patch(self.path, body))

        def do_POST(self):
            self._gate()

    httpd = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
