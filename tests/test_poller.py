from faults import classify
from models import Server
from thresholds import AlertRules
from poller import (
    CONFIRM_POLLS,
    FAST_INTERVAL,
    NORMAL_INTERVAL,
    Observation,
    Poller,
)


def server(serial="S1", rack=1):
    return Server(
        serial_number=serial, name=f"srv{serial}", ip="1.1.1.1", model="m",
        health="OK", bios_version="1", manufacturer="x", power_state="On",
        processor_model="p", memory="1", rack=rack, position=1, zone=1,
    )


class Env:
    def __init__(self):
        self.now = 0.0
        self.rules = AlertRules()
        self.sent: list[str] = []
        self.resolved: list[str] = []
        self.poller = Poller(
            clock=lambda: self.now,
            observe_fn=lambda s: Observation(),
            record_fn=lambda s, o: None,
            send=lambda k, m: self.sent.append(k),
            resolve=lambda k: self.resolved.append(k),
            rules_fn=lambda: self.rules,
        )

    def poll(self, srv, obs):
        self.poller.poll(srv, obs)

    def wait(self, seconds):
        self.now += seconds

    def interval(self, srv):
        t = self.poller.trackers[srv.serial_number]
        return self.poller.interval(t, self.now)


def fan_fault(name="Fan3"):
    return Observation(faults={f"fan:{name}": f"{name} reports 0 RPM"})


def psu_fault():
    return Observation(faults={"psu:PSU1": "PSU1 has failed"})


def test_blink_is_never_raised_and_returns_to_normal():
    e, s = Env(), server()
    e.poll(s, Observation())
    e.poll(s, fan_fault())
    assert e.interval(s) == FAST_INTERVAL  # confirming
    e.wait(5)
    e.poll(s, Observation())  # gone: it was a blink
    assert e.sent == []
    assert e.interval(s) == NORMAL_INTERVAL


def test_persistent_fault_is_raised_then_calms_down():
    e, s = Env(), server()
    for _ in range(CONFIRM_POLLS):
        e.poll(s, fan_fault())
        e.wait(FAST_INTERVAL)
    assert e.sent == ["server_fault:S1:fan:Fan3"]
    assert e.interval(s) == FAST_INTERVAL  # just changed, still settling
    e.wait(20)
    e.poll(s, fan_fault())  # still faulty, nothing new
    assert e.interval(s) == NORMAL_INTERVAL  # state stopped changing
    assert len(e.sent) == 1


def test_fault_resolves_after_recovery():
    e, s = Env(), server()
    for _ in range(CONFIRM_POLLS):
        e.poll(s, fan_fault())
    e.poll(s, Observation())
    assert e.resolved == []  # needs a second clean poll
    assert e.interval(s) == FAST_INTERVAL
    e.poll(s, Observation())
    assert e.resolved == ["server_fault:S1:fan:Fan3"]


def test_single_fan_fault_only_speeds_up_its_own_server():
    e = Env()
    a, b = server("A"), server("B")
    e.poll(b, Observation())
    e.poll(a, fan_fault())
    assert e.interval(a) == FAST_INTERVAL
    assert e.interval(b) == NORMAL_INTERVAL


def test_psu_fault_speeds_up_the_whole_rack_but_not_other_racks():
    e = Env()
    a, b, c = server("A", 1), server("B", 1), server("C", 2)
    for srv in (a, b, c):
        e.poll(srv, Observation())
    e.poll(a, psu_fault())
    assert e.interval(b) == FAST_INTERVAL
    assert e.interval(c) == NORMAL_INTERVAL


def test_rack_calms_down_even_while_psu_fault_persists():
    e = Env()
    a, b = server("A"), server("B")
    e.poll(b, Observation())
    for _ in range(CONFIRM_POLLS):
        e.poll(a, psu_fault())
        e.wait(FAST_INTERVAL)
    e.wait(60)
    e.poll(a, psu_fault())
    assert e.interval(b) == NORMAL_INTERVAL
    assert e.interval(a) == NORMAL_INTERVAL


def test_unreachable_and_health_use_the_server_health_key():
    e, s = Env(), server()
    for _ in range(CONFIRM_POLLS):
        e.poll(s, Observation(reachable=False, health="Unreachable"))
    assert e.sent == ["server_health:srvS1:rack1"]
    e.poll(s, Observation())
    e.poll(s, Observation())
    assert e.resolved == ["server_health:srvS1:rack1"]


def test_rollup_health_is_ignored_while_a_sensor_is_offline():
    e, s = Env(), server()
    for _ in range(CONFIRM_POLLS + 2):
        e.poll(s, Observation(health="Critical", health_trusted=False))
    assert e.sent == []
    assert e.interval(s) == NORMAL_INTERVAL
    for _ in range(CONFIRM_POLLS):
        e.poll(s, Observation(health="Critical"))
    assert e.sent == ["server_health:srvS1:rack1"]


def test_due_follows_interval():
    e, s = Env(), server()
    assert e.poller.due([s]) == [s]
    e.poll(s, Observation())
    assert e.poller.due([s]) == []
    e.wait(NORMAL_INTERVAL)
    assert e.poller.due([s]) == [s]


# --- classification -------------------------------------------------------

def fan(reading, state="Enabled", health="OK", low=900):
    return {"Name": "Fan3", "Reading": reading, "LowerThresholdCritical": low,
            "Status": {"State": state, "Health": health}}


def test_offline_fan_without_reading_is_unknown_not_broken():
    c = classify({"Fans": [fan(None, "UnavailableOffline", "Critical")]}, {})
    assert c.faults == {} and c.has_unknown


def test_real_fan_failures_are_detected():
    assert "fan:Fan3" in classify({"Fans": [fan(0)]}, {}).faults
    assert "fan:Fan3" in classify({"Fans": [fan(700, health="Critical")]}, {}).faults
    assert classify({"Fans": [fan(6000)]}, {}).faults == {}


def test_psu_and_redundancy_faults():
    power = {
        "PowerSupplies": [
            {"Name": "PSU1", "Status": {"State": "Enabled", "Health": "Critical"}},
            {"Name": "PSU2", "Status": {"State": "UnavailableOffline", "Health": "Critical"}},
        ],
        "Redundancy": [{"Name": "PSU Redundancy", "Status": {"State": "Enabled", "Health": "Critical"}}],
    }
    thermal = {"Redundancy": [{"Name": "Fan Redundancy", "Status": {"State": "Enabled", "Health": "OK"}}]}
    assert set(classify(thermal, power).faults) == {"psu:PSU1", "redundancy:PSU Redundancy"}


def test_fault_message_names_server_and_rack():
    msgs = []
    e = Env()
    e.poller.send = lambda k, m: msgs.append(m)
    s = server()
    for _ in range(CONFIRM_POLLS):
        e.poll(s, fan_fault())
    assert msgs == ["srvS1 (rack 1): Fan3 reports 0 RPM"]
