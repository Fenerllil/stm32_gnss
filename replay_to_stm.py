import csv
import os
import sys
import threading
import time
import serial
from serial.tools import list_ports

BAUD = 115200
HZ = 20.0


def choose_port():
    ports = [p.device for p in list_ports.comports() if "Bluetooth" not in p.device]
    if not ports:
        print("USB-UART адаптер не найден. Подключите переходник и повторите.")
        sys.exit(1)
    if len(ports) == 1:
        print(f"Выбран порт: {ports[0]}")
        return ports[0]

    print("Доступные порты:")
    for i, p in enumerate(ports):
        print(f"  [{i}] {p}")
    idx = input("Введите номер порта (Enter = 0): ").strip()
    return ports[int(idx)] if idx.isdigit() and int(idx) < len(ports) else ports[0]


def reader(ser: serial.Serial, out_csv: str, stop_event: threading.Event, counter: list):
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "tick_ms", "utc", "fix", "sats",
            "lat", "lon", "x_m", "y_m", "z_m",
            "speed_mps", "course_deg"
        ])
        while not stop_event.is_set():
            raw = ser.readline()
            if not raw:
                continue
            line = raw.decode("ascii", errors="ignore").strip()
            parts = line.split(",")
            if len(parts) == 11:
                writer.writerow(parts)
                counter[0] += 1
                if counter[0] % 20 == 0:  # печатаем раз в секунду, чтобы не засорять терминал
                    print(f"[STM32 #{counter[0]}] t={parts[1]} fix={parts[2]} | X={parts[6]}м Y={parts[7]}м Z={parts[8]}м")


def main():
    port = choose_port()
    print("\nПеретащите NMEA-лог в терминал:")
    log_path = input("> ").strip('\'" ').replace("\\ ", " ")
    if not os.path.isfile(log_path):
        print(f"Файл не найден: {log_path}")
        sys.exit(1)

    out_csv = os.path.splitext(log_path)[0] + "_stm32.csv"
    stop_event = threading.Event()
    received = [0]
    sent_gga = 0
    period = 1.0 / HZ

    with serial.Serial(port, BAUD, timeout=0.1) as ser:
        time.sleep(0.2)
        ser.reset_input_buffer()

        t = threading.Thread(target=reader, args=(ser, out_csv, stop_event, received), daemon=True)
        t.start()
        try:
            with open(log_path, "r", encoding="ascii", errors="ignore") as f:
                for raw_line in f:
                    idx = raw_line.find("$")
                    if idx == -1:
                        continue
                    nmea = raw_line[idx:].strip()
                    ser.write((nmea + "\r\n").encode("ascii"))

                    if len(nmea) >= 6 and nmea[3:6] == "GGA":
                        sent_gga += 1
                        time.sleep(period)
            time.sleep(0.5)  
        finally:
            stop_event.set()
            t.join()

    print(f"\nГотово: отправлено GGA = {sent_gga}, принято от STM32 = {received[0]}")
    print(f"Результат сохранён: {out_csv}")
    print("Теперь просто перетащите этот _stm32.csv в ваш скрипт отрисовки.")


if __name__ == "__main__":
    main()