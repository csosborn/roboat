from points import to_point


def test_gps_message_keeps_the_gpsd_era_fields_and_types():
    p = to_point({"src": "gps", "offset_s": 0, "utc_ms": 1791752678250, "error": 0,
                  "mode": 3, "sats": 8, "lat_e7": 377749000, "lon_e7": -1224194000,
                  "hspeed": 1.0, "track": 87, "alt": 12.3, "time": "2026-10-11T19:04:38.250Z"})
    assert p["measurement"] == "gps"
    assert p["time"] == 1791752678250 * 1000000
    f = p["fields"]
    assert f["lat"] == 37.7749 and f["lon"] == -122.4194
    assert isinstance(f["mode"], int) and isinstance(f["track"], float)
    assert f["time"] == "2026-10-11T19:04:38.250Z"


def test_gps_without_fix_has_no_position():
    p = to_point({"src": "gps", "error": 0, "mode": 1, "sats": 0})
    assert "lat" not in p["fields"] and "time" not in p


def test_status_drops_the_envelope():
    p = to_point({"src": "status", "offset_s": 0, "utc_ms": 5, "version": "abc", "boot": 1})
    assert p["fields"] == {"version": "abc", "boot": 1}
    assert p["time"] == 5000000


def test_unknown_source_ignored():
    assert to_point({"src": "nope"}) is None
    assert to_point({}) is None


def test_battery_estimate_fields():
    p = to_point({"src": "battery", "soc": 0.5, "cap": 9.1, "cap_min": 8.6, "cap_max": 9.6,
                  "sd": 0.5, "full_ah": 18.3, "basis": "knee"})
    assert p["measurement"] == "battery"
    assert p["fields"]["cap_ah"] == 9.1 and p["fields"]["soc_sd_ah"] == 0.5
    assert p["fields"]["full_ah"] == 18.3 and p["fields"]["basis"] == "knee"


def test_mppt_battery_temperature_is_optional():
    m = {"src": "mppt", "sol_v": 0.0, "sol_p": 0, "mppt_mode": "0", "mppt_epoch": 3,
         "load_i": 0.3, "batt_v": 13.2, "batt_i": -0.3, "mppt_total_kwh": 27.9}
    assert "batt_temp_c" not in to_point(m)["fields"]
    m["batt_temp_c"] = 16.25
    assert to_point(m)["fields"]["batt_temp_c"] == 16.25


def test_status_carries_the_cpu_temperature():
    m = {"src": "status", "utc_ms": 1795199571330, "offset_s": 0, "state": "PiAlive",
         "lipo_v": 4.2, "cpu_temp_c": 24.3}
    assert to_point(m)["fields"]["cpu_temp_c"] == 24.3


def test_temperatures_by_role():
    m = {"src": "temps", "utc_ms": 1795199571330, "offset_s": 0, "board_c": 24.5,
         "esc_c": 31, "water_c": -2.0625, "sensors": 3, "errors": 0}
    p = to_point(m)
    assert p["measurement"] == "temperature"
    assert p["fields"] == {"board_c": 24.5, "esc_c": 31.0, "water_c": -2.0625,
                           "sensors": 3, "errors": 0}
    assert isinstance(p["fields"]["esc_c"], float)


def test_temperatures_with_no_sensors_still_make_a_point():
    p = to_point({"src": "temps", "sensors": 0, "errors": 4})
    assert p["fields"] == {"sensors": 0, "errors": 4}


def test_temperatures_report_why_readings_were_dropped():
    p = to_point({"src": "temps", "sensors": 1, "errors": 0, "parasitic": 2, "no_power": 1})
    assert p["fields"] == {"sensors": 1, "errors": 0, "parasitic": 2, "no_power": 1}


def test_mppt_status_codes():
    m = {"src": "mppt", "sol_v": 18.4, "sol_p": 71, "mppt_mode": "2", "mppt_epoch": 3,
         "load_i": 0.3, "batt_v": 13.5, "batt_i": 4.8, "mppt_total_kwh": 28.8,
         "load_on": 1, "mppt_cs": 3, "mppt_err": 0, "off_reason": 16}
    f = to_point(m)["fields"]
    assert (f["charge_state"], f["error"], f["off_reason"]) == (3, 0, 16)
    assert "alarm_reason" not in f
