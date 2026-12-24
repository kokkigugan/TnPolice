"""Generate synthetic, realistic TN Police case folders for testing & evaluation (FR-15.7).

Creates TWO linked cases + an optional 100,000-row CDR file for performance verification (Section 16):
- data/sample_cases/Crime_101_2026/
    * cdr_airtel_meta.csv      (metadata lines above header row, call forwarding, night calls, spike)
    * ipdr_jio_nat.csv         (shared public IP with Crime 102!)
    * caf_subscribers.csv      (subscriber details, IMEI, address)
    * caf_doc.pdf              (native text-layer PDF CAF)
    * sbi_statement.csv        (layout 1: Debit/Credit, rapid credit->debit + round-amount transfer)
    * scanned_receipt.png      (image lacking text layer -> 'needs OCR')
    * corrupt_notes.bin        (unsupported extension -> reported & skipped)
- data/sample_cases/Crime_102_2026/
    * cdr_vi.csv               (shares phone 9876543210 & IMEI 356938035643809 with Crime 101!)
    * hdfc_statement.csv       (layout 2: Amount + DR/CR column)
    * ipdr_shared_ip.csv       (shares IP 103.24.55.10 with Crime 101!)
- data/sample_cases/perf_100k_cdr.csv (100,000 rows for NFR performance testing)
"""
from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLES = BASE_DIR / "data" / "sample_cases"


def _write_caf_pdf(path: Path) -> None:
    c = canvas.Canvas(str(path))
    y = 780
    lines = [
        "CUSTOMER APPLICATION FORM (CAF) - SYNTHETIC TEST RECORD",
        "Mobile: 9123456780",
        "Subscriber Name: Arunachalam S",
        "Father/Spouse Name: Subramanian K",
        "DOB: 1990-05-14",
        "Address: 18 Anna Salai, Madurai 625001",
        "ID Type: Aadhaar",
        "ID Number: 2345-6789-0123",
        "SIM/ICCID: 8991000987654321012",
        "IMEI at Activation: 356938035643811",
        "Activation Date: 2024-03-11",
        "Operator: Jio",
        "Circle: Tamil Nadu",
    ]
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 20
    c.save()


def _write_scanned_image(path: Path) -> None:
    img = Image.new("RGB", (600, 180), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((24, 30), "SYNTHETIC SCANNED BANK RECEIPT", fill=(0, 0, 0))
    d.text((24, 70), "UPI Ref: 412399887766 Amount: Rs 50000", fill=(0, 0, 0))
    d.text((24, 110), "Account: 12345678901234 Date: 12-03-2026", fill=(0, 0, 0))
    img.save(str(path))


def generate_all(include_100k: bool = True) -> dict[str, str]:
    c1 = SAMPLES / "Crime_101_2026"
    c2 = SAMPLES / "Crime_102_2026"
    c1.mkdir(parents=True, exist_ok=True)
    c2.mkdir(parents=True, exist_ok=True)

    # 1. CDR with 3 metadata lines above header row (FR-5.1)
    with open(c1 / "cdr_airtel_meta.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Telecom Service Provider: Airtel Tamil Nadu (SYNTHETIC)"])
        w.writerow(["Report Generated: 2026-03-20", "Period: 2026-03-01 to 2026-03-15"])
        w.writerow(["Notice Ref: TN-TEST-001"])
        w.writerow(["Calling Number", "Called Number", "Date Time", "Duration", "Call Type", "IMEI", "IMSI", "Cell ID", "Tower Location"])
        base = datetime(2026, 3, 10, 2, 15, 0)
        # Night calls (2 AM - 4 AM) + call forwarding + spike on 2026-03-12
        rows = [
            ["9876543210", "9840011223", "2026-03-10 02:15:00", 145, "OUT", "356938035643809", "404400112233445", "CELL-101", "T Nagar, Chennai"],
            ["9876543210", "9840011223", "2026-03-10 02:42:00", 210, "OUT", "356938035643809", "404400112233445", "CELL-101", "T Nagar, Chennai"],
            ["9840011223", "9876543210", "2026-03-10 03:10:00", 60, "IN", "356938035643809", "404400112233445", "CELL-102", "Guindy, Chennai"],
            ["9876543210", "9123456780", "2026-03-10 10:05:00", 95, "CALL_FORWARD", "356938035643809", "404400112233445", "CELL-103", "Velachery, Chennai"],
            ["9876543210", "9840011223", "2026-03-11 09:30:00", 300, "OUT", "356938035643809", "404400112233445", "CELL-101", "T Nagar, Chennai"],
            # Bad row to test FR-5.6 rejected row reporting (never discarded silently!)
            ["", "", "INVALID_DATE", 0, "OUT", "", "", "", ""],
        ]
        # Activity spike day: 12 calls on 2026-03-12
        for i in range(12):
            dt = datetime(2026, 3, 12, 9 + (i % 10), i * 4, 0)
            rows.append(["9876543210", "9840011223" if i % 2 == 0 else "9789001122", dt.strftime("%Y-%m-%d %H:%M:%S"), 60 + i * 10, "OUT", "356938035643809", "404400112233445", "CELL-104", "Adyar, Chennai"])
        for r in rows:
            w.writerow(r)

    # 2. IPDR CSV
    with open(c1 / "ipdr_jio_nat.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["MSISDN", "Source IP", "Source Port", "Destination IP", "Destination Port", "Session Start", "Session End", "Data Volume Bytes", "Public IP", "NAT Port"])
        w.writerow(["9876543210", "10.12.44.5", "51234", "142.250.183.78", "443", "2026-03-10 02:18:00", "2026-03-10 02:45:00", 5242880, "103.24.55.10", "40012"])
        w.writerow(["9876543210", "10.12.44.5", "51280", "172.67.190.12", "443", "2026-03-12 10:15:00", "2026-03-12 10:40:00", 9830400, "103.24.55.10", "40099"])

    # 3. CAF CSV
    with open(c1 / "caf_subscribers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Phone Number", "Subscriber Name", "Father/Spouse Name", "DOB", "Address", "ID Type", "ID Number", "SIM ICCID", "IMEI at Activation", "Activation Date", "Operator", "Circle"])
        w.writerow(["9876543210", "Suresh Kumar", "Ramesh Kumar", "1988-09-21", "42 Mount Road, Chennai 600002", "Aadhaar", "9876-5432-1098", "8991000123456789001", "356938035643809", "2023-07-01", "Airtel", "Tamil Nadu"])

    # 4. CAF Native PDF
    _write_caf_pdf(c1 / "caf_doc.pdf")

    # 5. Bank Statement Layout 1 (SBI: Debit/Credit + metadata lines + rapid credit->debit + round amounts + call-bank correlation)
    with open(c1 / "sbi_statement.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["State Bank of India - Account Statement (SYNTHETIC)"])
        w.writerow(["Account No: 3098765432101"])
        w.writerow(["Txn Date", "Narration", "Debit", "Credit", "Balance", "Mode", "Counterparty", "UPI Ref"])
        w.writerow(["2026-03-12 09:12:00", "UPI/CR/9876543210/REF11223344", "", "50000", "75000", "UPI", "Ravi Traders", "REF11223344"])
        w.writerow(["2026-03-12 09:28:00", "IMPS/DR/Mule Acct Transfer/REF55667788", "45000", "", "30000", "IMPS", "Vikram Enterprises", "REF55667788"])
        w.writerow(["2026-03-12 11:05:00", "UPI/CR/9840011223/REF99001122", "", "20000", "50000", "UPI", "Deepak M", "REF99001122"])

    # 6. Scanned Image (needs OCR) & unsupported file
    _write_scanned_image(c1 / "scanned_receipt.png")
    (c1 / "corrupt_notes.bin").write_bytes(b"\x00\x01\x02\x03UNSUPPORTED")

    # ---- CASE 2 (linked by phone, IMEI, IP, and account!) ----
    with open(c2 / "cdr_vi.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Calling Number", "Called Number", "Date Time", "Duration", "Call Type", "IMEI", "IMSI", "Cell ID", "Tower Location"])
        w.writerow(["9876543210", "9600112233", "2026-03-14 23:45:00", 180, "OUT", "356938035643809", "404400112233445", "CELL-209", "Coimbatore Central"])

    with open(c2 / "ipdr_shared_ip.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["MSISDN", "Source IP", "Source Port", "Destination IP", "Destination Port", "Session Start", "Session End", "Data Volume Bytes", "Public IP", "NAT Port"])
        w.writerow(["9600112233", "10.55.12.8", "52010", "142.250.183.78", "443", "2026-03-14 23:50:00", "2026-03-15 00:10:00", 2048000, "103.24.55.10", "41005"])

    # Bank Statement Layout 2 (HDFC: Amount + DR/CR column)
    with open(c2 / "hdfc_statement.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["HDFC Bank Statement - Synthetic"])
        w.writerow(["Account Number: 3098765432101"])
        w.writerow(["Date", "Particulars", "Amount", "DR/CR", "Closing Balance", "Ref No"])
        w.writerow(["2026-03-14 23:55:00", "UPI Transfer from 9876543210", "15000", "CR", "65000", "HDFC88990011"])

    perf_path = SAMPLES / "perf_100k_cdr.csv"
    if include_100k:
        rng = random.Random(42)
        base_dt = datetime(2026, 1, 1, 0, 0, 0)
        with open(perf_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Calling Number", "Called Number", "Date Time", "Duration", "Call Type", "IMEI", "IMSI", "Cell ID", "Tower Location"])
            for i in range(100_000):
                dt = base_dt + timedelta(seconds=i * 47)
                w.writerow([
                    f"98{rng.randint(10000000, 99999999)}",
                    f"97{rng.randint(10000000, 99999999)}",
                    dt.strftime("%Y-%m-%d %H:%M:%S"),
                    rng.randint(5, 600),
                    "OUT" if i % 2 == 0 else "IN",
                    f"35693803{rng.randint(1000000, 9999999)}",
                    f"404400{rng.randint(100000000, 999999999)}",
                    f"CELL-{rng.randint(1, 50)}",
                    "Chennai Metro",
                ])

    return {
        "case_1_folder": str(c1),
        "case_2_folder": str(c2),
        "perf_100k_cdr": str(perf_path),
    }


if __name__ == "__main__":
    paths = generate_all(include_100k=True)
    for k, v in paths.items():
        print(f"{k}: {v}")
