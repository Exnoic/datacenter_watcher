from notifications import classify_key, is_auto_managed


def test_classify_key():
    assert classify_key("server_fault:S1:fan:Fan3") == ("fan", "warning")
    assert classify_key("server_fault:S1:psu:PSU1") == ("psu", "critical")
    assert classify_key("server_fault:S1:redundancy:PSU Redundancy") == ("redundancy", "critical")
    assert classify_key("server_health:srv1:rack1") == ("health", "critical")
    assert classify_key("airflow:sensorA:rack1") == ("airflow", "warning")
    assert is_auto_managed("fan") and not is_auto_managed("other")
