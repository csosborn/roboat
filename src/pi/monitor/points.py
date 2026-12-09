"""Turns RP2040 telemetry messages into InfluxDB points.

When a message carries utc_ms (the RP2040's GPS-disciplined clock), the point
is timestamped with it. Otherwise InfluxDB stamps it on arrival with the Pi's
clock, which may be wrong after a boot until it syncs.
"""

ENVELOPE = ("src", "offset_s", "utc_ms", "seq")


def _status(m):
    return {k: v for k, v in m.items() if k not in ENVELOPE}


def _mppt(m):
    fields = {
        "solar_v": m["sol_v"],
        "solar_p": m["sol_p"],
        "tracker_mode": int(m["mppt_mode"]),
        "epoch": m["mppt_epoch"],
        "load_i": m["load_i"],
        "batt_v": m["batt_v"],
        "batt_i": m["batt_i"],
        "total_energy": m["mppt_total_kwh"],
    }
    if "load_on" in m:
        fields["load_on"] = int(m["load_on"])
    if "batt_temp_c" in m:
        fields["batt_temp_c"] = float(m["batt_temp_c"])
    for key, field in (("mppt_cs", "charge_state"), ("mppt_err", "error"),
                       ("off_reason", "off_reason"), ("alarm_reason", "alarm_reason")):
        if key in m:
            fields[field] = int(m[key])
    return fields


def _ina260(m):
    return {
        "logic_p": m["logic_p"],
        "logic_i": m["logic_i"],
        "batt_v": m["batt_v"],
        "logic_total_ah": m["logic_total_ah"],
    }


def _battery(m):
    return {
        "cap_ah": m["cap"],
        "cap_ah_max": m["cap_max"],
        "cap_ah_min": m["cap_min"],
        "soc": float(m["soc"]),
        **{k: v for k, v in (("soc_sd_ah", m.get("sd")), ("full_ah", m.get("full_ah")),
                             ("basis", m.get("basis"))) if v is not None},
    }


def _gps(m):
    # Field names and types match what the monitor wrote when gpsd was the source.
    fields = {"error": int(m.get("error", 0)), "mode": int(m["mode"]), "sats": int(m["sats"])}
    if "lat_e7" in m and "lon_e7" in m:
        fields["lat"] = m["lat_e7"] / 1e7
        fields["lon"] = m["lon_e7"] / 1e7
    for key in ("hspeed", "track", "alt"):
        if key in m:
            fields[key] = float(m[key])
    if "time" in m:
        fields["time"] = m["time"]
    return fields


_TEMPS_COUNTS = ("sensors", "errors", "unassigned", "parasitic", "no_power")


def _temps(m):
    # The DS18B20s, by role: board_c, esc_c, water_c. A sensor that didn't
    # answer is left out. Temperatures are always floats, so Influx's field
    # type doesn't depend on whether a reading happens to be whole.
    fields = {k: int(v) for k, v in m.items() if k in _TEMPS_COUNTS}
    for k, v in m.items():
        if k.endswith("_c"):
            fields[k] = float(v)
    return fields


MEASUREMENTS = {
    "status": ("rp2040_status", _status),
    "mppt": ("mppt", _mppt),
    "ina260": ("ina260", _ina260),
    "battery": ("battery", _battery),
    "gps": ("gps", _gps),
    "temps": ("temperature", _temps),
}


def to_point(message):
    """Returns an InfluxDB point dict, or None for an unrecognised source."""
    entry = MEASUREMENTS.get(message.get("src"))
    if entry is None:
        return None
    measurement, fields = entry
    point = {"measurement": measurement, "fields": fields(message)}
    utc_ms = message.get("utc_ms")
    if isinstance(utc_ms, int):
        point["time"] = utc_ms * 1000000
    return point
