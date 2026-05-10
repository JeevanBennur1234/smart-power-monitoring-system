# ============================================================
#  anomaly_detection.py
#  Isolation Forest for electricity theft / spike detection
#
#  TWO modes:
#    Train mode : reads CSV, trains model, saves to models/
#    Live mode  : loads saved model, watches MQTT in real-time
#
#  Run training: python anomaly_detection.py --mode train
#  Run live    : python anomaly_detection.py --mode live
#
#  Requires: pip install scikit-learn pandas paho-mqtt joblib
# ============================================================

import os
import json
import argparse
import pandas as pd
import numpy as np
import joblib
import paho.mqtt.client as mqtt
from datetime import datetime
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

# ── Config ────────────────────────────────────────────────────
MODELS_DIR   = "models"
MODEL_PATH   = os.path.join(MODELS_DIR, "isolation_forest.pkl")
SCALER_PATH  = os.path.join(MODELS_DIR, "scaler_if.pkl")
DATA_CSV     = "clean_power_data.csv"
OUTPUT_CSV   = "anomaly_output.csv"
MQTT_BROKER  = "localhost"
MQTT_PORT    = 1883
MQTT_TOPIC   = "power/data"
MQTT_ALERT   = "power/alert"

os.makedirs(MODELS_DIR, exist_ok=True)

# ============================================================
#  TRAIN MODE
# ============================================================
def run_train():
    print("\n[TRAIN] Loading data from:", DATA_CSV)

    # ── Load data ─────────────────────────────────────────────
    # Try simulator_data.csv if clean_power_data.csv not found
    csv_to_use = DATA_CSV
    if not os.path.exists(DATA_CSV):
        if os.path.exists("simulator_data.csv"):
            csv_to_use = "simulator_data.csv"
            print(f"[TRAIN] clean_power_data.csv not found — using simulator_data.csv")
        else:
            print(f"[ERROR] No CSV file found!")
            print(f"  → Run esp32_simulator.py for at least 5 minutes first")
            print(f"  → OR run fetch_data.py if InfluxDB is set up")
            return

    df = pd.read_csv(csv_to_use)
    print(f"[TRAIN] Loaded {len(df)} rows")
    print(f"[TRAIN] Columns: {df.columns.tolist()}")

    # ── Feature engineering ───────────────────────────────────
    # We use power + rolling stats as features for better accuracy
    df["power"] = pd.to_numeric(df["power"], errors="coerce")
    df = df.dropna(subset=["power"])

    df["power_rolling_mean"] = df["power"].rolling(window=5, min_periods=1).mean()
    df["power_rolling_std"]  = df["power"].rolling(window=5, min_periods=1).std().fillna(0)
    df["power_diff"]         = df["power"].diff().fillna(0)

    features = ["power", "power_rolling_mean", "power_rolling_std", "power_diff"]
    X = df[features].values

    # ── Scale features ────────────────────────────────────────
    scaler  = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    # ── Train Isolation Forest ────────────────────────────────
    # contamination = expected fraction of anomalies in data
    # 0.05 = we expect ~5% of readings to be anomalies
    print("[TRAIN] Training Isolation Forest (contamination=0.05)...")
    model = IsolationForest(
        n_estimators  = 100,
        contamination = 0.05,
        random_state  = 42,
        max_samples   = "auto",
    )
    model.fit(X_scaled)

    # ── Predict on training data ──────────────────────────────
    df["anomaly"] = model.predict(X_scaled)
    # Isolation Forest: 1 = normal, -1 = anomaly

    anomalies = df[df["anomaly"] == -1]
    print(f"\n[TRAIN] Results:")
    print(f"  Total readings : {len(df)}")
    print(f"  Anomalies found: {len(anomalies)} ({len(anomalies)/len(df)*100:.1f}%)")
    if len(anomalies) > 0:
        print(f"  Avg anomaly power: {anomalies['power'].mean():.1f} W")
        print(f"  Max anomaly power: {anomalies['power'].max():.1f} W")

    # ── Save model and scaler ─────────────────────────────────
    joblib.dump(model,  MODEL_PATH)
    joblib.dump(scaler, SCALER_PATH)
    print(f"\n[TRAIN] Model saved  : {MODEL_PATH}")
    print(f"[TRAIN] Scaler saved : {SCALER_PATH}")

    # ── Save output CSV ───────────────────────────────────────
    df.to_csv(OUTPUT_CSV, index=False)
    print(f"[TRAIN] Output saved : {OUTPUT_CSV}")

    # Show anomaly samples
    if len(anomalies) > 0:
        print(f"\n[TRAIN] Anomaly samples:")
        print(anomalies[["power"]].head(5).to_string(index=False))


# ============================================================
#  LIVE MODE — real-time MQTT anomaly detection
# ============================================================
def run_live():
    print("\n[LIVE] Starting real-time anomaly detector...")

    # ── Load saved model ──────────────────────────────────────
    if not os.path.exists(MODEL_PATH):
        print(f"[ERROR] Model not found: {MODEL_PATH}")
        print(f"  → Run first: python anomaly_detection.py --mode train")
        return

    model  = joblib.load(MODEL_PATH)
    scaler = joblib.load(SCALER_PATH)
    print(f"[LIVE] Model loaded from: {MODEL_PATH}")

    # Rolling buffer for feature computation
    power_history = []
    normal_count  = 0
    anomaly_count = 0

    def on_connect(client, userdata, flags, rc, *args):
        if rc == 0:
            print(f"[MQTT] Connected to broker")
            client.subscribe(MQTT_TOPIC)
            print(f"[MQTT] Subscribed to: {MQTT_TOPIC}")
            print(f"[LIVE] Watching for anomalies... Press Ctrl+C to stop\n")
        else:
            print(f"[MQTT] Connection failed, rc={rc}")

    def on_message(client, userdata, msg):
        nonlocal normal_count, anomaly_count

        try:
            data  = json.loads(msg.payload.decode())
            power = float(data.get("power", 0))
            ts    = datetime.now().strftime("%H:%M:%S")

            power_history.append(power)
            if len(power_history) > 10:
                power_history.pop(0)

            # Compute features same as training
            roll_mean = np.mean(power_history)
            roll_std  = np.std(power_history) if len(power_history) > 1 else 0
            diff      = power - power_history[-2] if len(power_history) > 1 else 0

            X = scaler.transform([[power, roll_mean, roll_std, diff]])
            prediction = model.predict(X)[0]

            if prediction == -1:
                anomaly_count += 1
                avg   = np.mean(power_history[:-1]) if len(power_history) > 1 else power
                excess = max(0, power - avg)

                print(f"[{ts}] *** ANOMALY ***  {power:.1f}W  "
                      f"(+{excess:.1f}W above normal)")

                # Publish alert to MQTT so genai_explainer.py can pick it up
                alert = json.dumps({
                    "alert_type" : "anomaly_detected",
                    "power"      : power,
                    "excess_w"   : round(excess, 1),
                    "timestamp"  : ts,
                    "message"    : f"Power spike: {power:.1f}W ({excess:.1f}W above normal)",
                })
                client.publish(MQTT_ALERT, alert)

            else:
                normal_count += 1
                print(f"[{ts}] normal          {power:.1f}W  "
                      f"[normal:{normal_count} | anomaly:{anomaly_count}]")

        except Exception as e:
            print(f"[ERROR] {e}")

    try:
        mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except AttributeError:
        mqttc = mqtt.Client()

    mqttc.on_connect = on_connect
    mqttc.on_message = on_message

    try:
        mqttc.connect(MQTT_BROKER, MQTT_PORT, 60)
        mqttc.loop_forever()
    except KeyboardInterrupt:
        print(f"\n[DONE] Normal: {normal_count} | Anomalies: {anomaly_count}")
    except ConnectionRefusedError:
        print("[ERROR] Cannot connect to MQTT broker")
        print("  → Run: mosquitto -v")


# ============================================================
#  ENTRY POINT
# ============================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Isolation Forest anomaly/theft detector"
    )
    parser.add_argument(
        "--mode",
        choices=["train", "live"],
        default="train",
        help="train = build model from CSV | live = watch MQTT stream"
    )
    args = parser.parse_args()

    print("=" * 55)
    print("  Anomaly Detection — Isolation Forest")
    print("=" * 55)

    if args.mode == "train":
        run_train()
    else:
        run_live()
