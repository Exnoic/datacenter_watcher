"""Run the adaptive poller against N mock BMCs (no database) and report
polls/s and the alerts it raised. Start the mocks first:

    python mockup_servers/redfish_mockup.py --count 200 --sensors 0 --control-port 0 --quiet
    uv run python benchmarks/poll_benchmark.py --count 200 --seconds 150
"""

import argparse
import collections
import time
from concurrent.futures import ThreadPoolExecutor

from models import Server
from poller import Poller
from thresholds import AlertRules


def make_server(i: int, port: int, per_rack: int) -> Server:
    return Server(
        serial_number=f"B{i}", name=f"bench{i}", ip=f"127.0.0.1:{port}", model="m",
        health="OK", bios_version="1", manufacturer="x", power_state="On",
        processor_model="p", memory="1", rack=i // per_rack, position=i % per_rack, zone=1,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--base-port", type=int, default=8001)
    ap.add_argument("--seconds", type=float, default=150)
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    raised: list[str] = []
    resolved: list[str] = []
    poller = Poller(
        record_fn=lambda s, o: None,
        send=lambda k, m: raised.append(k),
        resolve=lambda k: resolved.append(k),
        rules_fn=AlertRules,
    )
    servers = [make_server(i, args.base_port + i, 10) for i in range(args.count)]
    start = time.monotonic()
    with ThreadPoolExecutor(args.workers) as pool:
        while time.monotonic() - start < args.seconds:
            due = poller.due(servers)
            list(pool.map(poller.poll, due))
            time.sleep(0.2)
    elapsed = time.monotonic() - start
    kinds = collections.Counter(k.split(":", 2)[0] + ":" + (k.split(":")[-2] if "fault" in k else "") for k in raised)
    print(f"servers={args.count} elapsed={elapsed:.0f}s polls={poller.polls} "
          f"polls/s={poller.polls / elapsed:.1f}")
    print(f"alerts raised={len(raised)} resolved={len(resolved)} by kind={dict(kinds)}")


if __name__ == "__main__":
    main()
