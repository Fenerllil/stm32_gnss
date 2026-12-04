import csv
import datetime
import os
import sys
import serial
from serial.tools import list_ports

BAUD = 115200  # скорость USART2 (STM32 -> ПК)

FIX_NAMES = {
    "0": "NO_FIX",
    "1": "SINGLE",
    "2": "DGPS",
    "4": "RTK_FIX",
    "5": "RTK_FLOAT",
}


def choose_port():
    ports = [p for p in list_ports.comports() if "Bluetooth" not in p.device]
    if not ports:
        print("USB-UART адаптер не найден. Подключите переходник и повторите.")
        sys.exit(1)

    print("Доступные порты (выберите USB-UART переходник, НЕ Type-C приёмника):")
    for i, p in enumerate(ports):
        print(f"  [{i}] {p.device}  ({p.description})")

    idx = input("Введите номер порта (Enter = 0): ").strip()
    selected = ports[int(idx)] if idx.isdigit() and int(idx) < len(ports) else ports[0]
    return selected.device


def main():
    port = choose_port()
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_csv = os.path.abspath(f"um982_{stamp}_stm32.csv")

    count = 0
    last_fix = None

    print(f"\nСлушаем {port} ({BAUD} бод) -> запись в:\n  {out_csv}")
    print("Нажмите Ctrl+C для остановки записи.\n")

    with serial.Serial(port, BAUD, timeout=0.5) as ser, \
         open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "tick_ms", "utc", "fix", "sats",
            "lat", "lon", "x_m", "y_m", "z_m",
            "speed_mps", "course_deg"
        ])
        ser.reset_input_buffer()

        try:
            while True:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode("ascii", errors="ignore").strip()
                parts = line.split(",")
                if len(parts) != 11:
                    continue

                writer.writerow(parts)
                count += 1

                fix_code = parts[2]
                fix_changed = (fix_code != last_fix)
                last_fix = fix_code

                
                if fix_changed or count % 20 == 0:
                    f.flush()  
                    fix_label = FIX_NAMES.get(fix_code, fix_code)
                    print(
                        f"[#{count}] t={parts[1]} {fix_label}({fix_code}) sats={parts[3]} | "
                        f"X={parts[6]}м Y={parts[7]}м Z={parts[8]}м | v={parts[9]}м/с"
                    )
        except KeyboardInterrupt:
            pass

    print(f"\nГотово: сохранено {count} эпох.")
    print(f"Файл: {out_csv}")
    print("Перетащите этот файл в nmea_parser.py для графика и расчёта СКО.")


if __name__ == "__main__":
    main()