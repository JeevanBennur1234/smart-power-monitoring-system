# ============================================================
#  bill_generator.py
#  Generates electricity bill from sensor data
#
#  Run: python bill_generator.py
#  Output: bill_YYYY_MM_DD.pdf + console summary
#
#  Requires: pip install fpdf2 pandas
# ============================================================

import os
import pandas as pd
from datetime import datetime

try:
    from fpdf import FPDF
    PDF_OK = True
except ImportError:
    PDF_OK = False
    print("[WARN] fpdf2 not installed — text-only bill will be shown")
    print("  → Run: pip install fpdf2")

# ── Config ────────────────────────────────────────────────────
RATE_PER_KWH = 8.50     # BESCOM Karnataka (corrected from old ₹6)
FIXED_CHARGE = 30.00    # fixed monthly charge (approximate)
INTERVAL_SEC = 5        # seconds between readings

# ── Find data file ────────────────────────────────────────────
def load_power_data():
    for csv_file in ["clean_power_data.csv", "simulator_data.csv", "power_data.csv"]:
        if os.path.exists(csv_file):
            print(f"[DATA] Reading: {csv_file}")
            return pd.read_csv(csv_file), csv_file
    print("[ERROR] No CSV data file found!")
    print("  → Run esp32_simulator.py for a few minutes first")
    return None, None


def calculate_bill(df):
    """Calculate all billing metrics from dataframe."""
    df["power"] = pd.to_numeric(df["power"], errors="coerce")
    df = df.dropna(subset=["power"])

    # Energy: each row = INTERVAL_SEC seconds
    interval_h = INTERVAL_SEC / 3600
    total_kwh  = (df["power"].sum() * interval_h) / 1000

    # Stats
    avg_power  = df["power"].mean()
    max_power  = df["power"].max()
    min_power  = df["power"].min()

    # Anomaly count (from anomaly_output.csv if exists)
    anomaly_count = 0
    if os.path.exists("anomaly_output.csv"):
        try:
            adf = pd.read_csv("anomaly_output.csv")
            anomaly_count = len(adf[adf["anomaly"] == -1])
        except Exception:
            pass

    # Bill calculation (BESCOM Karnataka slab rates, approximate)
    # 0-30 units  : Rs.3.15/unit
    # 31-100 units: Rs.6.00/unit
    # 101-200 units: Rs.7.25/unit
    # 201+ units  : Rs.8.50/unit
    if total_kwh <= 30:
        energy_charge = total_kwh * 3.15
    elif total_kwh <= 100:
        energy_charge = (30 * 3.15) + ((total_kwh - 30) * 6.00)
    elif total_kwh <= 200:
        energy_charge = (30 * 3.15) + (70 * 6.00) + ((total_kwh - 100) * 7.25)
    else:
        energy_charge = (30 * 3.15) + (70 * 6.00) + (100 * 7.25) + ((total_kwh - 200) * 8.50)

    total_bill = energy_charge + FIXED_CHARGE

    return {
        "date"           : datetime.now().strftime("%Y-%m-%d"),
        "total_kwh"      : total_kwh,
        "avg_power"      : avg_power,
        "max_power"      : max_power,
        "min_power"      : min_power,
        "row_count"      : len(df),
        "anomaly_count"  : anomaly_count,
        "energy_charge"  : energy_charge,
        "fixed_charge"   : FIXED_CHARGE,
        "total_bill"     : total_bill,
        "effective_rate" : total_bill / total_kwh if total_kwh > 0 else 0,
    }


def print_bill(bill):
    """Print bill to console."""
    print("\n" + "=" * 50)
    print("   SMART ELECTRICITY BILL")
    print("   BESCOM Karnataka | IoT Energy Monitor")
    print("=" * 50)
    print(f"   Date           : {bill['date']}")
    print(f"   Readings       : {bill['row_count']}")
    print(f"   Duration       : {bill['row_count'] * INTERVAL_SEC / 60:.1f} minutes")
    print("-" * 50)
    print(f"   Total Energy   : {bill['total_kwh']:.4f} kWh")
    print(f"   Average Power  : {bill['avg_power']:.1f} W")
    print(f"   Peak Power     : {bill['max_power']:.1f} W")
    print(f"   Anomalies      : {bill['anomaly_count']}")
    print("-" * 50)
    print(f"   Energy Charge  : Rs. {bill['energy_charge']:.2f}")
    print(f"   Fixed Charge   : Rs. {bill['fixed_charge']:.2f}")
    print("   " + "-" * 30)
    print(f"   TOTAL DUE      : Rs. {bill['total_bill']:.2f}")
    print(f"   Effective Rate : Rs. {bill['effective_rate']:.2f}/kWh")
    print("=" * 50)


def generate_pdf(bill, filename=None):
    """Generate PDF bill. Returns filename."""
    if not PDF_OK:
        print("[PDF] fpdf2 not installed — text bill shown above")
        return None

    if filename is None:
        filename = f"bill_{bill['date'].replace('-', '_')}.pdf"

    pdf = FPDF()
    pdf.add_page()
    pdf.set_margins(20, 20, 20)

    # Header
    pdf.set_font("Helvetica", "B", 22)
    pdf.cell(0, 14, "Electricity Bill", ln=True, align="C")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 7, "Smart IoT Energy Monitor | BESCOM Karnataka", ln=True, align="C")
    pdf.cell(0, 7, f"Billing Period: {bill['date']}", ln=True, align="C")
    pdf.ln(4)

    # Divider
    pdf.set_draw_color(200, 200, 200)
    pdf.line(20, pdf.get_y(), 190, pdf.get_y())
    pdf.ln(5)

    # Meter info
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Meter Information", ln=True)
    pdf.set_font("Helvetica", "", 10)
    info_rows = [
        ("Consumer ID",  "room_meter_01"),
        ("Connection",   "LT - Domestic"),
        ("Tariff",       "BESCOM Karnataka Domestic Slab"),
        ("Readings",     f"{bill['row_count']} (every {INTERVAL_SEC}s)"),
    ]
    for label, value in info_rows:
        pdf.cell(80, 7, label, border="B")
        pdf.cell(0, 7, value, border="B", ln=True)
    pdf.ln(5)

    # Consumption
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Consumption Details", ln=True)
    pdf.set_font("Helvetica", "", 10)
    cons_rows = [
        ("Total Energy Consumed", f"{bill['total_kwh']:.4f} kWh"),
        ("Average Power",        f"{bill['avg_power']:.1f} W"),
        ("Peak Power",           f"{bill['max_power']:.1f} W"),
        ("Minimum Power",        f"{bill['min_power']:.1f} W"),
        ("Anomalies Detected",   str(bill["anomaly_count"])),
    ]
    for label, value in cons_rows:
        pdf.cell(80, 7, label, border="B")
        pdf.cell(0, 7, value, border="B", ln=True)
    pdf.ln(5)

    # Bill breakdown
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Bill Breakdown", ln=True)
    pdf.set_font("Helvetica", "", 10)
    bill_rows = [
        ("Energy Charges (slab rate)", f"Rs. {bill['energy_charge']:.2f}"),
        ("Fixed / Meter Charge",       f"Rs. {bill['fixed_charge']:.2f}"),
    ]
    for label, value in bill_rows:
        pdf.cell(80, 7, label, border="B")
        pdf.cell(0, 7, value, border="B", ln=True)

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_fill_color(240, 240, 240)
    pdf.cell(80, 10, "TOTAL AMOUNT DUE", fill=True, border=1)
    pdf.cell(0, 10, f"Rs. {bill['total_bill']:.2f}", fill=True, border=1, ln=True)
    pdf.ln(3)

    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(0, 5, f"Effective rate: Rs. {bill['effective_rate']:.2f}/kWh (BESCOM slab rates applied)")
    pdf.ln(8)
    pdf.set_text_color(0, 0, 0)

    # Note about anomalies
    if bill["anomaly_count"] > 0:
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(180, 0, 0)
        pdf.cell(0, 6, f"Note: {bill['anomaly_count']} power anomaly/anomalies detected this period.", ln=True)
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 6, "Run genai_explainer.py --mode daily for AI analysis.", ln=True)
        pdf.set_text_color(0, 0, 0)
        pdf.ln(3)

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


# ── Main ──────────────────────────────────────────────────────
if __name__ == "__main__":
    df, source = load_power_data()
    if df is not None:
        bill = calculate_bill(df)
        print_bill(bill)
        pdf_file = generate_pdf(bill)
        if pdf_file:
            print(f"\n[DONE] Open {pdf_file} to view your bill")
        else:
            print(f"\n[DONE] Install fpdf2 for PDF: pip install fpdf2")
