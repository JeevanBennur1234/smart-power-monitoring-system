# Real-Time Power Consumption Forecaster + Anomaly-Based Theft Detector
## IoT + ML + GenAI Project | ESP32 + ACS712 + Gemini API

---

## What This Project Does
- **Reads** current & voltage from ESP32 + ACS712 + ZMPT101B sensors every 5 seconds
- **Stores** data in InfluxDB time-series database via MQTT
- **Detects** anomalies (theft/spikes) using Isolation Forest ML model in real-time
- **Forecasts** future consumption using LSTM deep learning model
- **Explains** every anomaly in English + Kannada using Google Gemini AI (FREE)
- **Generates** daily PDF electricity bill automatically
- **Displays** live dashboard at http://localhost:5000
- **Alerts** via Telegram bot (optional)

---

## Project Folder Structure
```
IOT_Final/
├── README.md                  ← This file
├── .env                       ← Your API keys (create from .env.template)
├── .env.template              ← Template - copy to .env and fill keys
│
├── esp32_simulator.py         ← Run this instead of hardware (for testing)
├── dashboard_server.py        ← Flask web dashboard (http://localhost:5000)
├── mqtt_to_influx.py          ← Saves MQTT data to InfluxDB
├── fetch_data.py              ← Exports InfluxDB data to CSV
├── anomaly_detection.py       ← Isolation Forest - trains and saves model
├── lstm_model.py              ← LSTM - trains and saves forecasting model
├── genai_explainer.py         ← Gemini AI - real alerts in English + Kannada
├── main_system.py             ← ALL-IN-ONE: MQTT + ML + GenAI combined
├── bill_generator.py          ← Generates PDF electricity bill
│
├── firmware/
│   └── esp32_firmware/
│       └── esp32_firmware.ino ← Flash this to your ESP32
│
├── templates/
│   └── index.html             ← Dashboard UI
│
└── models/                    ← Trained ML models saved here
    ├── isolation_forest.pkl   ← Created by anomaly_detection.py
    └── lstm_model.h5          ← Created by lstm_model.py
```

---

## Step-by-Step Setup

### Step 1: Install Python dependencies
```bash
pip install flask flask-socketio paho-mqtt pandas scikit-learn
pip install tensorflow numpy google-genai python-dotenv
pip install fpdf2 requests influxdb-client joblib
```

### Step 2: Get FREE Gemini API Key
1. Go to https://aistudio.google.com/app/apikey
2. Sign in with Google account
3. Click "Create API Key"
4. Copy the key (starts with `AIza...`)
5. FREE tier: 15 requests/min, 1500/day — more than enough

### Step 3: Create your .env file
```bash
# Copy template
cp .env.template .env
# Open .env and paste your Gemini API key
```

### Step 4: Install Mosquitto MQTT Broker
- Windows: Download from https://mosquitto.org/download/
- Run: `mosquitto -v`

### Step 5: Install InfluxDB (optional - can skip for basic testing)
- Download from https://www.influxdata.com/downloads/
- Or skip - the simulator writes directly to CSV too

---

## How to Run (Laptop - No Hardware)

Open 3 separate terminals:

**Terminal 1 - MQTT Broker:**
```bash
mosquitto -v
```

**Terminal 2 - Dashboard:**
```bash
python dashboard_server.py
# Open browser: http://localhost:5000
```

**Terminal 3 - Simulator (acts as ESP32):**
```bash
python esp32_simulator.py
```

**Terminal 4 - GenAI Alerts (the main feature):**
```bash
python genai_explainer.py --mode live
```

---

## How to Run with Real ESP32 Hardware
1. Open `firmware/esp32_firmware/esp32_firmware.ino` in Arduino IDE
2. Update WiFi credentials and broker IP
3. Flash to ESP32
4. Run `dashboard_server.py` and `genai_explainer.py --mode live`

---

## Daily Bill Generation
```bash
python genai_explainer.py --mode daily
# Creates: bill_YYYY_MM_DD.pdf
```

---

## Common Errors and Fixes

| Error | Fix |
|-------|-----|
| `ConnectionRefusedError` on MQTT | Run `mosquitto -v` first |
| `ModuleNotFoundError: google.genai` | Run `pip install google-genai` |
| `API_KEY_INVALID` | Check .env file, key starts with `AIza` |
| `FileNotFoundError: clean_power_data.csv` | Run simulator first for 1 min, then `fetch_data.py` |
| `models/isolation_forest.pkl not found` | Run `python anomaly_detection.py` first |
| `models/lstm_model.h5 not found` | Run `python lstm_model.py` first |
| `NameError: power` in main_system | Fixed in this version |
| paho-mqtt `TypeError` | Fixed - uses CallbackAPIVersion.VERSION1 |

---

## Hardware Wiring (When Hardware Arrives)

```
ACS712 (20A):
  OUT  → ESP32 GPIO35
  VCC  → ESP32 5V
  GND  → ESP32 GND
  (Live AC wire passes through ACS712 IP+/IP-)

ZMPT101B:
  OUT  → ESP32 GPIO34
  VCC  → ESP32 5V
  GND  → ESP32 GND
  (L/N of mains connected to sensor input)

Power Supply:
  Use HLK-5M05 SMPS module for safe 5V from mains
  NEVER touch live AC wires when powered
```

---

## Project Tech Stack
| Layer | Technology |
|-------|-----------|
| Hardware | ESP32, ACS712 20A, ZMPT101B |
| Communication | MQTT (Mosquitto broker) |
| Database | InfluxDB (time-series) |
| ML Model 1 | Isolation Forest (anomaly/theft detection) |
| ML Model 2 | LSTM (power consumption forecasting) |
| Gen AI | Google Gemini 2.0 Flash (FREE) |
| Language | Kannada + English alerts |
| Dashboard | Flask + Socket.IO + Chart.js |
| Bill | PDF auto-generated (fpdf2) |
| Alerts | Telegram Bot (optional) |
