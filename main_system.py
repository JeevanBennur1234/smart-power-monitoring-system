# ============================================================
#  main_system.py
#  ALL-IN-ONE: MQTT + Isolation Forest + Gemini AI
#  Run this single file to get real-time detection + alerts
#
#  Run: python main_system.py
#
#  What this does:
#    1. Loads trained Isolation Forest model
#    2. Listens to MQTT power/data topic
#    3. Classifies each reading: normal or anomaly
#    4. If anomaly → calls Gemini AI for English + Kannada explanation
#    5. Prints everything to console
#    6. Sends Telegram alert (optional)
#
#  PREREQUISITE: Run these first:
#    python anomaly_detection.py --mode train
#    (needs models/isolation_forest.pkl to exist)
# ============================================================

import os
import json
import time
import joblib
import numpy as np
import pandas as pd
import paho.mqtt.client as mqtt
from datetime import datetime
from collections import deque

# ── Load .env ─────────────────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Config ────────────────────────────────────────────────────
MQTT_BROKER    = os.getenv("MQTT_BROKER", "localhost")
MQTT_PORT      = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC     = "power/data"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
RATE_PER_KWH   = float(os.getenv("RATE_PER_KWH", "8.50"))
MODEL_PATH     = "models/isolation_forest.pkl"
SCALER_PATH    = "models/scaler_if.pkl"
DATA_CSV       = "clean_power_data.csv"
ALERT_COOLDOWN = 120  # seconds between AI alerts

# ── State ─────────────────────────────────────────────────────
STATE = {
    "session_kwh"   : 0.0,
    "anomaly_count" : 0,
    "normal_count"  : 0,
    "last_alert_ts" : 0,
    "start_time"    : time.time(),
}
power_history = deque(maxlen=10)

# ── Load Isolation Forest model ───────────────────────────────
print("=" * 55)
print("  Smart Energy Monitor — All-in-One")
print("=" * 55)

model  = None
scaler = None

if os.path.exists(MODEL_PATH) and os.path.exists(SCALER_PATH):
    try:
        model  = joblib.load(MODEL_PATH)
        scaler = joblib.load(SCALER_PATH)
        print(f"[OK] Isolation Forest model loaded")
    except Exception as e:
        print(f"[WARN] Could not load model: {e}")
else:
    print(f"[WARN] Model not found at {MODEL_PATH}")
    print(f"  → Run first: python anomaly_detection.py --mode train")
    print(f"  → Using simple threshold detection as fallback")

# Load average power from CSV for baseline
baseline_power = 270.0
for csv_file in [DATA_CSV, "simulator_data.csv"]:
    if os.path.exists(csv_file):
        try:
            df = pd.read_csv(csv_file)
            baseline_power = float(pd.to_numeric(df["power"], errors="coerce").mean())
            print(f"[OK] Baseline from {csv_file}: {baseline_power:.1f}W")
            break
        except Exception:
            pass

# ── Gemini AI import ──────────────────────────────────────────
GEMINI_OK = False
try:
    from google import genai as gai
    GEMINI_OK = True
except ImportError:
    pass


def call_gemini(power, baseline, excess_w, ts) -> dict:
    """Call Gemini API and return parsed English + Kannada response."""
    if not GEMINI_OK or not GEMINI_API_KEY or "PASTE" in GEMINI_API_KEY:
        # Fallback: template response
        return {
            "english": (
                f"Power spike of {power:.0f}W detected (normal: {baseline:.0f}W). "
                f"Excess of {excess_w:.0f}W may indicate electric iron or high-wattage appliance."
            ),
            "kannada": (
                f"ಇಂದು {power:.0f}W ವಿದ್ಯುತ್ ಬಳಕೆ ದಾಖಲಾಗಿದೆ. "
                f"ಸಾಮಾನ್ಯ ಮಿತಿಗಿಂತ {excess_w:.0f}W ಹೆಚ್ಚಾಗಿದೆ."
            ),
        }

    try:
        client = gai.Client(api_key=GEMINI_API_KEY)
        prompt = (
            f"Smart home energy alert in Karnataka, India.\n"
            f"Detected: {power:.1f}W (normal: {baseline:.1f}W, excess: {excess_w:.1f}W) at {ts}.\n"
            f"Possible causes: electric iron 1000-2000W, geyser 1500W, AC 1500W.\n"
            f"Write 2 sentences in English explaining the likely cause.\n"
            f"Then write the same 2 sentences in Kannada (ಕನ್ನಡ).\n"
            f"Format:\nENGLISH: <text>\nKANNADA: <text>"
        )
        resp   = client.models.generate_content(model="gemini-2.0-flash-lite", contents=prompt)
        text   = resp.text.strip()
        result = {"english": "", "kannada": ""}
        for line in text.splitlines():
            if line.startswith("ENGLISH:"):
                result["english"] = line[8:].strip()
            elif line.startswith("KANNADA:"):
                result["kannada"] = line[8:].strip()
        return result
    except Exception as e:
        return {"english": f"Anomaly detected: {power:.1f}W", "kannada": f"ಅಸಾಮಾನ್ಯ ಬಳಕೆ: {power:.1f}W"}


def is_anomaly(power: float) -> bool:
    """
    Detect anomaly using:
      - Isolation Forest model (if loaded)
      - Simple threshold fallback (if model not available)
    """
    if model is not None and scaler is not None:
        hist = list(power_history)
        if len(hist) < 1:
            hist = [power]
        roll_mean = np.mean(hist)
        roll_std  = np.std(hist) if len(hist) > 1 else 0
        diff      = power - hist[-1] if len(hist) > 1 else 0
        X = scaler.transform([[power, roll_mean, roll_std, diff]])
        return model.predict(X)[0] == -1
    else:
        # Simple threshold: flag if 50% above baseline
        return power > baseline_power * 1.5


# ── MQTT Callbacks ────────────────────────────────────────────
def on_connect(client, userdata, flags, rc, *args):
    if rc == 0:
        print(f"[MQTT] Connected to broker")
        client.subscribe(MQTT_TOPIC)
        print(f"[MQTT] Subscribed to: {MQTT_TOPIC}")
        print(f"\n{'Time':8s}  {'Status':14s}  {'Power':>7s}  {'kWh':>9s}  {'Cost':>8s}")
        print("-" * 55)
    else:
        print(f"[MQTT] Failed to connect, rc={rc}")
        print("  → Is Mosquitto running? Run: mosquitto -v")


def on_message(client, userdata, msg):
    try:
        data  = json.loads(msg.payload.decode())
        power = float(data.get("power", 0))
        ts    = datetime.now().strftime("%H:%M:%S")

        # Track history and kWh
        power_history.append(power)
        STATE["session_kwh"] += (power * 5 / 3600) / 1000

        # Detect anomaly
        spike = is_anomaly(power)

        if spike:
            STATE["anomaly_count"] += 1
            excess_w    = max(0.0, power - baseline_power)
            excess_cost = (excess_w * 5 / 3600 / 1000) * RATE_PER_KWH

            print(f"{ts:8s}  {'*** ANOMALY ***':14s}  {power:6.0f}W  "
                  f"{STATE['session_kwh']:8.4f}kWh  "
                  f"Rs.{STATE['session_kwh']*RATE_PER_KWH:5.2f}")

            # Call Gemini (with cooldown to avoid hitting rate limits)
            now = time.time()
            if now - STATE["last_alert_ts"] >= ALERT_COOLDOWN:
                STATE["last_alert_ts"] = now
                print(f"\n  [AI] Calling Gemini (anomaly #{STATE['anomaly_count']})...")
                result = call_gemini(power, baseline_power, excess_w, ts)
                print(f"  English : {result['english']}")
                print(f"  Kannada : {result['kannada']}")
                cost_str = f"Rs.{excess_cost:.2f}"
                print(f"  Extra cost: {cost_str}\n")
            else:
                wait = int(ALERT_COOLDOWN - (time.time() - STATE["last_alert_ts"]))
                print(f"  [cooldown] AI alert in {wait}s")

        else:
            STATE["normal_count"] += 1
            print(f"{ts:8s}  {'normal':14s}  {power:6.0f}W  "
                  f"{STATE['session_kwh']:8.4f}kWh  "
                  f"Rs.{STATE['session_kwh']*RATE_PER_KWH:5.2f}")

    except Exception as e:
        print(f"[ERROR] {e}")


# ── Setup MQTT client ─────────────────────────────────────────
try:
    mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
except AttributeError:
    mqttc = mqtt.Client()

mqttc.on_connect = on_connect
mqttc.on_message = on_message

print(f"\n[MQTT] Connecting to {MQTT_BROKER}:{MQTT_PORT}...")

try:
    mqttc.connect(MQTT_BROKER, MQTT_PORT, 60)
    print("[START] Running... Press Ctrl+C to stop\n")
    mqttc.loop_forever()

except KeyboardInterrupt:
    elapsed = (time.time() - STATE["start_time"]) / 60
    s = STATE["session_kwh"]
    print(f"\n{'='*55}")
    print(f"  Session Summary")
    print(f"{'='*55}")
    print(f"  Duration  : {elapsed:.1f} minutes")
    print(f"  Energy    : {s:.4f} kWh")
    print(f"  Cost      : Rs.{s * RATE_PER_KWH:.2f}")
    print(f"  Normal    : {STATE['normal_count']} readings")
    print(f"  Anomalies : {STATE['anomaly_count']} detected")
    mqttc.disconnect()

except ConnectionRefusedError:
    print("\n[ERROR] Cannot connect to MQTT broker!")
    print("  → Open a new terminal and run: mosquitto -v")
    print("  → Then run this script again")
