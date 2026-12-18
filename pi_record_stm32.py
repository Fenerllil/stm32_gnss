#!/usr/bin/env python3
import argparse
import csv
import datetime
from pathlib import Path
import serial

BAUD = 115200
FIX_NAMES = {"0": "NO_FIX", "1": "SINGLE", "2": "DGPS", "4": "RTK_FIX", "5": "RTK_FLOAT"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", default="/dev/ttyUSB0", help="Порт от STM32 USART2 (или /dev/serial/by-id/...)")
    p.add_argument("--baud", type=int, default=BAUD)
    p.add_argument("--out-dir", default="/home/pi/gnss_logs")
    args = p.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_csv = out_dir / f"um982_{stamp}_stm32.csv"

    count = 0
    last_fix = None
    with serial.Serial(args.port, args.baud, timeout=0.5) as ser, out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["tick_ms", "utc", "fix", "sats", "lat", "lon", "x_m", "y_m", "z_m", "speed_mps", "course_deg"])
        ser.reset_input_buffer()
        print(f"[LOG] {args.port} @ {args.baud} -> {out_csv}", flush=True)
        try:
            while True:
                raw = ser.readline()
                if not raw:
                    continue
                parts = raw.decode("ascii", errors="ignore").strip().split(",")
                if len(parts) != 11:
                    continue
                writer.writerow(parts)
                count += 1
                fix_code = parts[2]
                if fix_code != last_fix or count % 20 == 0:
                    f.flush()
                    last_fix = fix_code
                    print(f"[#{count}] {FIX_NAMES.get(fix_code, fix_code)}({fix_code}) X={parts[6]} Y={parts[7]} Z={parts[8]}", flush=True)
        except KeyboardInterrupt:
            print(f"\n[DONE] {count} эпох -> {out_csv}", flush=True)


if __name__ == "__main__":
    main()