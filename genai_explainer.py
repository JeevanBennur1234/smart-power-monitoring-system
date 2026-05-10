# ============================================================
#  genai_explainer.py
#  Real Gen AI alerts using Google Gemini API (FREE)
#
#  Features:
#    - Real Gemini AI call (not hardcoded string)
#    - English explanation of every anomaly
#    - Kannada (ಕನ್ನಡ) translation
#    - Daily summary with PDF bill
#    - Telegram alerts (optional)
#    - 120 second cooldown to avoid API spam
#
#  TWO MODES:
#    Live mode  : python genai_explainer.py --mode live
#    Daily mode : python genai_explainer.py --mode daily
#
#  Setup:
#    1. Get FREE Gemini key: https://aistudio.google.com/app/apikey
#    2. Create .env file with GEMINI_API_KEY=AIza...
#    3. pip install google-genai python-dotenv paho-mqtt pandas fpdf2
# ============================================================

import os
import json
import time
import argparse
import pandas as pd
import paho.mqtt.client as mqtt
from datetime import datetime, timedelta
from collections import deque

# ── Load .env file ────────────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv()
    print("[ENV] .env file loaded")
except ImportError:
    pass  # use system environment variables

# ── Read config from environment ──────────────────────────────
GEMINI_API_KEY     = os.getenv("GEMINI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
RATE_PER_KWH       = float(os.getenv("RATE_PER_KWH", "8.50"))
MQTT_BROKER        = os.getenv("MQTT_BROKER", "localhost")
MQTT_PORT          = int(os.getenv("MQTT_PORT", "1883"))

MQTT_TOPIC   = "power/data"
MQTT_ALERT   = "power/alert"
DATA_CSV     = "clean_power_data.csv"
ANOMALY_CSV  = "anomaly_output.csv"
SUMMARY_LOG  = "daily_summaries.json"
ALERT_COOLDOWN = 120   # seconds between Telegram alerts

# ── Import Gemini SDK ─────────────────────────────────────────
try:
    from google import genai as google_genai
    GEMINI_OK = True
except ImportError:
    GEMINI_OK = False
    print("[WARN] google-genai not installed → pip install google-genai")

# ── Import Telegram ───────────────────────────────────────────
try:
    import requests
    REQUESTS_OK = True
except ImportError:
    REQUESTS_OK = False

# ── Import PDF ────────────────────────────────────────────────
try:
    from fpdf import FPDF
    PDF_OK = True
except ImportError:
    PDF_OK = False
    print("[WARN] fpdf2 not installed → pip install fpdf2")

# ── Mutable state (avoids nonlocal issues) ────────────────────
STATE = {
    "session_kwh"  : 0.0,
    "anomaly_count": 0,
    "last_alert"   : 0,
    "baseline"     : 270.0,
}
live_buffer = deque(maxlen=100)


# ============================================================
#  GEMINI API CALL
# ============================================================
def ask_gemini(prompt: str, max_tokens: int = 500) -> str:
    """
    Send prompt to Google Gemini and return response text.
    Falls back to template if API key missing or call fails.

    Free tier limits:
      - 15 requests per minute
      - 1500 requests per day
      - gemini-2.0-flash-lite is fastest and cheapest
    """
    if not GEMINI_OK:
        print("[AI] google-genai not installed — using fallback")
        return _fallback_response()

    if not GEMINI_API_KEY or GEMINI_API_KEY == "AIzaSy-PASTE-YOUR-KEY-HERE":
        print("[AI] Gemini API key not set in .env — using fallback")
        return _fallback_response()

    try:
        client   = google_genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model    = "gemini-2.0-flash-lite",   # fastest, free
            contents = prompt,
        )
        return response.text.strip()

    except Exception as e:
        err = str(e)
        if "API_KEY_INVALID" in err or "PERMISSION_DENIED" in err:
            print(f"[AI] Invalid API key — check .env file")
        elif "RESOURCE_EXHAUSTED" in err or "quota" in err.lower():
            print(f"[AI] Rate limit hit — using fallback (try again in 1 min)")
        elif "SAFETY" in err:
            print(f"[AI] Content blocked by safety filter — using fallback")
        else:
            print(f"[AI] Gemini error: {err}")
        return _fallback_response()


def _fallback_response() -> str:
    """
    Template response used when Gemini API is not available.
    This is a hardcoded string — not AI generated.
    Still useful for testing the pipeline.
    """
    return (
        "ENGLISH: Your room is showing unusually high power consumption above the normal baseline. "
        "This could be caused by a high-wattage appliance like an electric iron (1000-2000W) or "
        "geyser (1500-2000W) being used, or potentially unauthorized use of electricity.\n"
        "KANNADA: ನಿಮ್ಮ ಕೊಠಡಿಯಲ್ಲಿ ಸಾಮಾನ್ಯ ಮಿತಿಗಿಂತ ಹೆಚ್ಚು ವಿದ್ಯುತ್ ಬಳಕೆ ಕಂಡುಬಂದಿದೆ. "
        "ಎಲೆಕ್ಟ್ರಿಕ್ ಇಸ್ತ್ರಿ ಅಥವಾ ಗೀಜರ್ ನಂತಹ ಹೆಚ್ಚಿನ ವ್ಯಾಟ್ ಉಪಕರಣ ಬಳಕೆಯಾಗಿರಬಹುದು."
    )


# ============================================================
#  PROMPT BUILDERS
# ============================================================
def build_anomaly_prompt(power, baseline, excess_w, excess_kwh, excess_cost, ts):
    return f"""You are a smart energy assistant for a home in Karnataka, India.

A power anomaly was just detected by the IoT sensor:
- Time: {ts}
- Current reading: {power:.1f} W
- Normal baseline: {baseline:.1f} W
- Excess power: {excess_w:.1f} W ({excess_w/max(baseline,1)*100:.0f}% above normal)
- Extra energy used: {excess_kwh:.4f} kWh
- Extra cost (BESCOM ₹{RATE_PER_KWH}/kWh): ₹{excess_cost:.2f}

Normal appliances in this room: ceiling fan 75W, tube light 40W, phone charger 10W, laptop 65W.
High-wattage devices that could cause this: electric iron 1000-2000W, geyser 1500-2000W, AC 1500W.

Write a short alert (2-3 sentences each):
1. Name the most likely appliance causing this spike based on the wattage.
2. Say if this looks like accidental use or suspicious theft/tampering.
3. Translate the same message to Kannada (ಕನ್ನಡ).

Reply EXACTLY in this format (no extra text):
ENGLISH: <your English explanation>
KANNADA: <ಕನ್ನಡ ಅನುವಾದ>"""


def build_daily_prompt(stats):
    anom = (
        f"- {stats['anomaly_count']} anomalies detected, biggest spike: {stats['max_power']:.0f}W "
        f"at {stats['spike_time']}, extra cost: ₹{stats['anomaly_cost']:.2f}"
        if stats["anomaly_count"] > 0
        else "- No anomalies detected. Usage was normal."
    )
    return f"""You are a smart energy assistant for a home in Karnataka, India.

Daily energy report for {stats['date']}:
- Total energy consumed: {stats['total_kwh']:.3f} kWh
- Average power: {stats['avg_power']:.0f} W
- Peak power: {stats['max_power']:.0f} W
- Today's bill: ₹{stats['total_cost']:.2f} (BESCOM rate ₹{RATE_PER_KWH}/kWh)
{anom}
- Yesterday: {stats.get('yesterday_kwh', 'N/A')} kWh

Write a friendly daily energy report. Include:
1. ENGLISH SUMMARY (3-4 sentences): describe consumption level, likely causes, one energy-saving tip.
2. BILL line showing today's cost.
3. ALERT: either "No suspicious activity." or "Suspicious spike at <time> — possible <appliance>."
4. KANNADA SUMMARY (2-3 sentences in ಕನ್ನಡ).

Reply EXACTLY in this format:
ENGLISH: <summary>
BILL: Today's bill: ₹{stats['total_cost']:.2f}
ALERT: <status line>
KANNADA: <ಕನ್ನಡ ಸಾರಾಂಶ>"""


# ============================================================
#  PARSE GEMINI RESPONSE
# ============================================================
def parse_response(text: str) -> dict:
    """Extract ENGLISH, KANNADA, BILL, ALERT fields from response."""
    result = {"english": "", "kannada": "", "bill": "", "alert": "", "raw": text}
    key, buf = None, []

    for line in text.strip().splitlines():
        matched = False
        for tag in ("ENGLISH", "KANNADA", "BILL", "ALERT"):
            if line.startswith(f"{tag}:"):
                if key and buf:
                    result[key] = " ".join(buf).strip()
                key = tag.lower()
                buf = [line[len(tag)+1:].strip()]
                matched = True
                break
        if not matched and key and line.strip():
            buf.append(line.strip())

    if key and buf:
        result[key] = " ".join(buf).strip()

    return result


# ============================================================
#  TELEGRAM SENDER
# ============================================================
def send_telegram(message: str) -> bool:
    """Send a message via Telegram bot. Returns True if sent."""
    if not REQUESTS_OK:
        return False
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False  # silently skip if not configured

    try:
        url  = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        resp = requests.post(url, data={
            "chat_id"   : TELEGRAM_CHAT_ID,
            "text"      : message,
            "parse_mode": "HTML",
        }, timeout=10)
        if resp.status_code == 200:
            print("[Telegram] Sent!")
            return True
        else:
            print(f"[Telegram] Failed: {resp.text[:100]}")
            return False
    except Exception as e:
        print(f"[Telegram] Error: {e}")
        return False


def format_anomaly_msg(parsed, power, cost, ts):
    return (
        f"⚡ <b>Power Anomaly Detected</b>\n"
        f"🕐 {ts}\n\n"
        f"📊 Power: {power:.1f}W | Extra cost: ₹{cost:.2f}\n\n"
        f"🇬🇧 <b>English:</b>\n{parsed['english']}\n\n"
        f"🇮🇳 <b>ಕನ್ನಡ:</b>\n{parsed['kannada']}"
    )


def format_daily_msg(parsed, stats):
    icon = "✅" if "No suspicious" in parsed.get("alert", "") else "⚠️"
    return (
        f"📅 <b>Daily Report — {stats['date']}</b>\n\n"
        f"⚡ Total: {stats['total_kwh']:.3f} kWh\n"
        f"💰 {parsed.get('bill', 'Bill: ₹'+str(round(stats['total_cost'],2)))}\n"
        f"{icon} {parsed.get('alert', '')}\n\n"
        f"🇬🇧 {parsed['english']}\n\n"
        f"🇮🇳 {parsed['kannada']}"
    )


# ============================================================
#  PDF BILL GENERATOR
# ============================================================
def generate_pdf_bill(stats: dict, parsed: dict) -> str:
    """
    Create a PDF electricity bill.
    Returns path to saved file, or empty string if fpdf2 not installed.
    """
    if not PDF_OK:
        print("[PDF] fpdf2 not installed — skipping PDF")
        print("  → Run: pip install fpdf2")
        return ""

    filename = f"bill_{stats['date'].replace('-', '_')}.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_margins(20, 20, 20)

    # Title
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, "Smart Electricity Bill", ln=True, align="C")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 7, "IoT + ML + Gemini AI  |  BESCOM Karnataka", ln=True, align="C")
    pdf.ln(5)
    pdf.set_draw_color(180, 180, 180)
    pdf.line(20, pdf.get_y(), 190, pdf.get_y())
    pdf.ln(6)

    # Details
    rows = [
        ("Billing Date",     stats["date"]),
        ("Device ID",        "room_meter_01"),
        ("Total Energy",     f"{stats['total_kwh']:.4f} kWh"),
        ("Average Power",    f"{stats['avg_power']:.1f} W"),
        ("Peak Power",       f"{stats['max_power']:.1f} W"),
        ("Anomalies",        str(stats["anomaly_count"])),
        ("BESCOM Rate",      f"Rs. {RATE_PER_KWH:.2f} / kWh"),
        ("TOTAL AMOUNT DUE", f"Rs. {stats['total_cost']:.2f}"),
    ]
    for label, value in rows:
        bold = label == "TOTAL AMOUNT DUE"
        pdf.set_font("Helvetica", "B" if bold else "", 10)
        pdf.cell(80, 8, label, border="B")
        pdf.set_font("Helvetica", "B" if bold else "", 10)
        pdf.cell(0, 8, value, border="B", ln=True)

    pdf.ln(8)

    # AI Analysis
    if parsed.get("english"):
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "AI Analysis (Gemini):", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, parsed["english"])
        pdf.ln(3)

    if parsed.get("alert"):
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "Anomaly Status:", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, parsed["alert"])

    # Footer
    pdf.set_y(-25)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(150, 150, 150)
    pdf.cell(0, 5,
             f"Auto-generated by Smart Energy Monitor | {datetime.now().strftime('%d %b %Y %H:%M')}",
             align="C")

    pdf.output(filename)
    print(f"[PDF] Bill saved: {filename}")
    return filename


# ============================================================
#  DAILY STATS CALCULATOR
# ============================================================
def get_daily_stats() -> dict:
    """Read CSV files and compute today's summary statistics."""

    # Try multiple CSV sources
    df = None
    for csv_file in [DATA_CSV, "simulator_data.csv", "power_data.csv"]:
        if os.path.exists(csv_file):
            df = pd.read_csv(csv_file)
            print(f"[STATS] Reading: {csv_file} ({len(df)} rows)")
            break

    if df is None:
        print("[ERROR] No CSV data found — run simulator first")
        return {}

    df["time"]  = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df["power"] = pd.to_numeric(df["power"], errors="coerce")
    df = df.dropna(subset=["time", "power"])

    # Filter today's data
    today_utc = pd.Timestamp.now(tz="UTC").normalize()
    df_today  = df[df["time"] >= today_utc]
    if df_today.empty:
        print("[STATS] No data for today — using all available data")
        df_today = df

    interval_h = 5 / 3600  # each row = 5 seconds
    total_kwh  = (df_today["power"].sum() * interval_h) / 1000

    # Yesterday
    yesterday_kwh = None
    df_yest = df[(df["time"] >= today_utc - timedelta(days=1)) & (df["time"] < today_utc)]
    if not df_yest.empty:
        yesterday_kwh = (df_yest["power"].sum() * interval_h) / 1000

    # Anomaly stats from anomaly_output.csv
    anomaly_count, anomaly_cost, spike_time = 0, 0.0, "N/A"
    try:
        if os.path.exists(ANOMALY_CSV):
            adf = pd.read_csv(ANOMALY_CSV)
            adf["time"] = pd.to_datetime(adf["time"], utc=True, errors="coerce")
            adf_today   = adf[(adf["time"] >= today_utc) & (adf["anomaly"] == -1)]
            anomaly_count = len(adf_today)
            if anomaly_count > 0:
                avg_p        = df_today["power"].mean()
                anomaly_cost = max(0.0,
                    (adf_today["power"] - avg_p).clip(lower=0).sum() * interval_h / 1000 * RATE_PER_KWH)
                best_idx = adf_today["power"].values.argmax()
                spike_time = str(adf_today.iloc[best_idx]["time"])[:16]
    except Exception as e:
        print(f"[STATS] Anomaly file warning: {e}")

    return {
        "date"         : datetime.now().strftime("%Y-%m-%d"),
        "total_kwh"    : total_kwh,
        "yesterday_kwh": f"{yesterday_kwh:.3f}" if yesterday_kwh else "N/A",
        "avg_power"    : float(df_today["power"].mean()),
        "max_power"    : float(df_today["power"].max()),
        "min_power"    : float(df_today["power"].min()),
        "total_cost"   : total_kwh * RATE_PER_KWH,
        "anomaly_count": anomaly_count,
        "anomaly_cost" : anomaly_cost,
        "spike_time"   : spike_time,
        "row_count"    : len(df_today),
    }


# ============================================================
#  LIVE MODE — watches MQTT, calls Gemini on every anomaly
# ============================================================
def run_live():
    print("\n[LIVE] Starting real-time Gen AI alert system")
    print(f"[LIVE] Broker: {MQTT_BROKER}:{MQTT_PORT}")
    print(f"[LIVE] Gemini: {'READY' if (GEMINI_OK and GEMINI_API_KEY) else 'FALLBACK MODE'}")
    print(f"[LIVE] Telegram: {'READY' if (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID) else 'NOT SET (console only)'}")
    print()

    # Load baseline from existing data
    for csv_file in [DATA_CSV, "simulator_data.csv"]:
        if os.path.exists(csv_file):
            try:
                df = pd.read_csv(csv_file)
                STATE["baseline"] = float(pd.to_numeric(df["power"], errors="coerce").mean())
                print(f"[LIVE] Baseline from {csv_file}: {STATE['baseline']:.1f}W")
                break
            except Exception:
                pass

    def on_connect(client, userdata, flags, rc, *args):
        if rc == 0:
            print(f"[MQTT] Connected")
            client.subscribe(MQTT_TOPIC)
            print(f"[LIVE] Monitoring {MQTT_TOPIC} — press Ctrl+C to stop\n")
            print(f"{'Time':10s}  {'Status':14s}  {'Power':>7s}  {'kWh':>8s}  {'Cost':>8s}")
            print("-" * 55)
        else:
            print(f"[MQTT] Failed rc={rc} — is Mosquitto running?")

    def on_message(client, userdata, msg):
        try:
            data  = json.loads(msg.payload.decode())
            power = float(data.get("power", 0))
            ts    = datetime.now().strftime("%H:%M:%S")

            # Accumulate kWh
            STATE["session_kwh"] += (power * 5 / 3600) / 1000

            # Update rolling baseline (non-spike readings only)
            live_buffer.append(power)
            if len(live_buffer) >= 10:
                normals = [p for p in live_buffer if p < STATE["baseline"] * 1.5]
                if normals:
                    STATE["baseline"] = sum(normals) / len(normals)

            is_spike    = power > STATE["baseline"] * 1.5
            excess_w    = max(0.0, power - STATE["baseline"])
            excess_kwh  = (excess_w * 5 / 3600) / 1000
            excess_cost = excess_kwh * RATE_PER_KWH

            status = "*** SPIKE ***" if is_spike else "normal"
            print(f"{ts:10s}  {status:14s}  {power:6.0f}W  "
                  f"{STATE['session_kwh']:7.4f}kWh  "
                  f"Rs.{STATE['session_kwh']*RATE_PER_KWH:5.2f}")

            if is_spike:
                STATE["anomaly_count"] += 1
                now = time.time()

                if now - STATE["last_alert"] >= ALERT_COOLDOWN:
                    STATE["last_alert"] = now
                    print(f"\n[GEMINI] Spike detected at {power:.1f}W — calling Gemini AI...")

                    prompt   = build_anomaly_prompt(power, STATE["baseline"],
                                                    excess_w, excess_kwh, excess_cost, ts)
                    response = ask_gemini(prompt)
                    parsed   = parse_response(response)

                    print(f"\n{'='*55}")
                    print(f"  ENGLISH : {parsed['english']}")
                    print(f"  KANNADA : {parsed['kannada']}")
                    print(f"{'='*55}\n")

                    send_telegram(format_anomaly_msg(parsed, power, excess_cost, ts))

                else:
                    wait = int(ALERT_COOLDOWN - (time.time() - STATE["last_alert"]))
                    print(f"  [cooldown] next alert in {wait}s")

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
        s = STATE["session_kwh"]
        print(f"\n[SESSION] {s:.4f} kWh | Rs.{s*RATE_PER_KWH:.2f} | "
              f"Anomalies: {STATE['anomaly_count']}")
        mqttc.disconnect()
    except ConnectionRefusedError:
        print("\n[ERROR] Cannot connect to MQTT broker!")
        print("  → Run in a separate terminal: mosquitto -v")


# ============================================================
#  DAILY MODE — end-of-day summary, PDF bill, Telegram report
# ============================================================
def run_daily():
    print("\n[DAILY] Generating daily summary...")
    stats = get_daily_stats()
    if not stats:
        return

    print(f"[DAILY] {stats['row_count']} readings | "
          f"{stats['total_kwh']:.4f} kWh | Rs.{stats['total_cost']:.2f} | "
          f"{stats['anomaly_count']} anomalies")

    print("[GEMINI] Calling Gemini for daily summary...")
    response = ask_gemini(build_daily_prompt(stats), max_tokens=600)
    parsed   = parse_response(response)

    # Print to console
    print(f"\n{'='*55}")
    print(f"  DATE    : {stats['date']}")
    print(f"  kWh     : {stats['total_kwh']:.4f}")
    print(f"  COST    : Rs.{stats['total_cost']:.2f}")
    print(f"  ENGLISH : {parsed['english']}")
    print(f"  BILL    : {parsed.get('bill', '')}")
    print(f"  ALERT   : {parsed.get('alert', '')}")
    print(f"  KANNADA : {parsed['kannada']}")
    print(f"{'='*55}")

    # Save to JSON log
    try:
        log = []
        if os.path.exists(SUMMARY_LOG):
            with open(SUMMARY_LOG, "r", encoding="utf-8") as f:
                log = json.load(f)
        log.append({
            "date"   : stats["date"],
            "stats"  : {k: str(v) for k, v in stats.items()},
            "english": parsed["english"],
            "kannada": parsed["kannada"],
            "bill"   : parsed.get("bill", ""),
            "alert"  : parsed.get("alert", ""),
        })
        with open(SUMMARY_LOG, "w", encoding="utf-8") as f:
            json.dump(log, f, ensure_ascii=False, indent=2)
        print(f"[LOG] Saved to {SUMMARY_LOG}")
    except Exception as e:
        print(f"[WARN] Log save error: {e}")

    # PDF bill
    generate_pdf_bill(stats, parsed)

    # Telegram
    sent = send_telegram(format_daily_msg(parsed, stats))
    if not sent:
        print("[INFO] Telegram not configured — report shown above only")

    print("\n[DAILY] Done!")


# ============================================================
#  ENTRY POINT
# ============================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="GenAI Power Explainer (Gemini + Kannada)"
    )
    parser.add_argument(
        "--mode",
        choices=["live", "daily"],
        default="live",
        help="live=real-time MQTT alerts | daily=end-of-day summary + PDF"
    )
    args = parser.parse_args()

    print("=" * 55)
    print("  Smart Power Monitor — Gemini AI + ಕನ್ನಡ")
    print("=" * 55)
    print(f"  Mode      : {args.mode.upper()}")
    print(f"  Gemini    : {'KEY SET' if (GEMINI_OK and GEMINI_API_KEY and 'PASTE' not in GEMINI_API_KEY) else 'NOT SET — will use fallback'}")
    print(f"  Telegram  : {'SET' if (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID) else 'NOT SET (console only)'}")
    print(f"  Rate      : Rs.{RATE_PER_KWH}/kWh (BESCOM Karnataka)")
    print("=" * 55)

    if args.mode == "live":
        run_live()
    else:
        run_daily()
