# ============================================================
#  esp32_simulator.py
#  Simulates ESP32 + ACS712 + ZMPT101B sensor readings.
#  Use this when you don't have hardware yet.
#
#  What it does:
#    - Publishes realistic power data to MQTT every 5 seconds
#    - Injects random anomaly spikes (simulates theft/iron)
#    - Saves all readings to simulator_data.csv (for ML training)
#
#  Run: python esp32_simulator.py
#  Requires: pip install paho-mqtt
# ============================================================

import paho.mqtt.client as mqtt
import time, random, json, csv, os
from datetime import datetime

MQTT_BROKER  = "localhost"
MQTT_PORT    = 1883
MQTT_TOPIC   = "power/data"
INTERVAL_SEC = 5
OUTPUT_CSV   = "simulator_data.csv"

BASE_LOAD_W  = 190   # fan(75) + light(40) + charger(10) + laptop(65)

# Shared mutable state so generate_reading() works standalone
_sim = {
    "kwh_total"     : 0.0,
    "reading_count" : 0,
    "spike_active"  : False,
    "spike_end"     : 0,
    "session_start" : time.time(),
}


def generate_reading() -> dict:
    """
    Generate one realistic power reading.
    Safe to import and call in unit tests — no MQTT/CSV side effects.
    Returns dict: voltage, current, power, kwh_total, spike, timestamp
    """
    _sim["reading_count"] += 1
    now  = time.time()
    hour = datetime.now().hour

    # Time-of-day factor
    if 23 <= hour or hour < 6:
        factor = 0.3
    elif 9 <= hour < 17:
        factor = 0.7
    else:
        factor = 1.0

    power = BASE_LOAD_W * factor * random.uniform(0.95, 1.05)

    # Inject spike every 60 readings (~5 min) to simulate theft/iron
    if not _sim["spike_active"] and _sim["reading_count"] % 60 == 0:
        _sim["spike_end"]    = now + random.uniform(60, 180)
        _sim["spike_active"] = True

    if _sim["spike_active"]:
        if now < _sim["spike_end"]:
            power += random.uniform(1800, 2200)
        else:
            _sim["spike_active"] = False

    voltage = random.uniform(218, 242)
    current = power / voltage
    _sim["kwh_total"] += (power * INTERVAL_SEC / 3600) / 1000

    return {
        "voltage"  : round(voltage, 2),
        "current"  : round(current, 3),
        "power"    : round(power, 2),
        "kwh_total": round(_sim["kwh_total"], 4),
        "timestamp": now,
        "spike"    : _sim["spike_active"],
    }


if __name__ == "__main__":
    print("=" * 55)
    print("  ESP32 Power Sensor Simulator")
    print("=" * 55)
    print(f"  Broker    : {MQTT_BROKER}:{MQTT_PORT}")
    print(f"  CSV output: {OUTPUT_CSV}")
    print(f"  Base load : {BASE_LOAD_W}W")
    print("=" * 55)

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except AttributeError:
        client = mqtt.Client()

    mqtt_ok = False
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_start()
        mqtt_ok = True
        print("[OK] Connected to MQTT broker")
    except Exception as e:
        print(f"[WARN] MQTT unavailable — CSV-only mode ({e})")
        print("  Start Mosquitto in another terminal: mosquitto -v")

    csv_file   = open(OUTPUT_CSV, "w", newline="")
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow(["time", "voltage", "current", "power", "kwh_total", "spike"])
    print(f"\n[RUNNING] Press Ctrl+C to stop\n")
    print(f"{'Time':10s}  {'Status':14s}  {'Voltage':>7s}  {'Power':>6s}  {'kWh':>8s}")
    print("-" * 55)

    try:
        while True:
            data   = generate_reading()
            ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            if mqtt_ok:
                try:
                    client.publish(MQTT_TOPIC, json.dumps({
                        "voltage": data["voltage"], "current": data["current"],
                        "power": data["power"],     "timestamp": data["timestamp"],
                    }))
                except Exception:
                    pass

            csv_writer.writerow([ts_str, data["voltage"], data["current"],
                                  data["power"], data["kwh_total"],
                                  1 if data["spike"] else 0])
            csv_file.flush()

            status = "*** SPIKE ***" if data["spike"] else "normal"
            print(f"{ts_str[11:]:10s}  {status:14s}  "
                  f"{data['voltage']:6.1f}V  {data['power']:5.0f}W  "
                  f"{data['kwh_total']:7.4f}kWh")
            time.sleep(INTERVAL_SEC)

    except KeyboardInterrupt:
        kwh = _sim["kwh_total"]
        print(f"\n[STOPPED] {_sim['reading_count']} readings | {kwh:.4f} kWh | Rs.{kwh*8.5:.2f}")
        print(f"[CSV] Saved to: {OUTPUT_CSV}")
        csv_file.close()
        if mqtt_ok:
            client.loop_stop(); client.disconnect()
