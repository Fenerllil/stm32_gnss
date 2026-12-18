import base64
import socket
import sys
import threading
import time
import serial
from serial.tools import list_ports

# === ЗАПОЛНИТЕ ДАННЫЕ SMARTRTKNET ===
NTRIP_HOST = "rtk.smartrtknet.ru"      # например, "rtk.smartrtknet.ru" или IP
NTRIP_PORT = 8007                 # стандартный порт NTRIP (уточните в кабинете)
NTRIP_MOUNTPOINT = "VRS.MSM5"   # оставьте "" чтобы посмотреть список всех точек
NTRIP_USER = "fenerllil"
NTRIP_PASS = "SevaLexa"

UM982_BAUD = 115200               # скорость USB Type-C (COM3) на UM982
GGA_INTERVAL_S = 2.0              # период отправки GGA на кастер (для VRS/Nearest)

FIX_NAMES = {
    "0": "NO_FIX",
    "1": "SINGLE",
    "2": "DGPS",
    "4": "RTK_FIX",
    "5": "RTK_FLOAT",
}

SETUP_COMMANDS = [
    "MODE ROVER",
    "UNLOG COM1",
    "CONFIG COM1 230400",
    "GPGGA COM1 0.05",
    "GPRMC COM1 0.05",
    "GPGGA COM3 1",
    "SAVECONFIG",
]


def choose_port() -> str:
    ports = [
        p for p in list_ports.comports()
        if "Bluetooth" not in p.device and "debug-console" not in p.device
    ]
    if not ports:
        print("Порт UM982 не найден. Подключите приёмник по USB Type-C.")
        sys.exit(1)

    print("Доступные порты (выберите USB Type-C приёмника UM982, НЕ переходник STM32):")
    for i, p in enumerate(ports):
        print(f"  [{i}] {p.device}  ({p.description})")

    idx = input("Введите номер порта (Enter = 0): ").strip()
    selected = ports[int(idx)] if idx.isdigit() and int(idx) < len(ports) else ports[0]
    return selected.device


def configure_um982(ser: serial.Serial) -> None:
    print("\nОтправляем настройки портов в UM982...")
    ser.reset_input_buffer()
    for cmd in SETUP_COMMANDS:
        ser.write((cmd + "\r\n").encode("ascii"))
        time.sleep(0.15)
        while ser.in_waiting:
            resp = ser.readline().decode("ascii", errors="ignore").strip()
            if "command" in resp.lower() or "ok" in resp.lower() or "error" in resp.lower():
                print(f"  [UM982] {resp}")
    print("Настройка завершена и сохранена в памяти приёмника.\n")


def nmea_reader(ser: serial.Serial, state: dict, stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            raw = ser.readline()
        except serial.SerialException:
            break
        if not raw:
            continue
        line = raw.decode("ascii", errors="ignore").strip()
        idx = line.find("$")
        if idx == -1:
            continue
        nmea = line[idx:]
        if len(nmea) >= 6 and nmea[3:6] == "GGA":
            parts = nmea.split(",")
            if len(parts) >= 8:
                state["fix"] = parts[6] or "0"
                state["sats"] = parts[7] or "0"
                # Сохраняем GGA для отправки на кастер только если есть координаты
                if parts[2] and parts[4]:
                    state["last_gga"] = nmea + "\r\n"


def connect_ntrip() -> tuple[socket.socket, bytes]:
    auth = base64.b64encode(f"{NTRIP_USER}:{NTRIP_PASS}".encode("utf-8")).decode("ascii")
    request = (
        f"GET /{NTRIP_MOUNTPOINT} HTTP/1.0\r\n"
        f"User-Agent: NTRIP PythonUM982/1.0\r\n"
        f"Authorization: Basic {auth}\r\n"
        f"\r\n"
    ).encode("ascii")

    sock = socket.create_connection((NTRIP_HOST, NTRIP_PORT), timeout=10.0)
    sock.settimeout(10.0)
    sock.sendall(request)

    first_chunk = sock.recv(4096)
    if not first_chunk:
        sock.close()
        raise ConnectionError("Сервер закрыл соединение без ответа.")

    if first_chunk.startswith(b"SOURCETABLE"):
        data = first_chunk
        sock.settimeout(2.0)
        try:
            while True:
                more = sock.recv(4096)
                if not more:
                    break
                data += more
        except socket.timeout:
            pass
        sock.close()
        print("\n=== Доступные Mountpoint на сервере ===")
        for line in data.decode("utf-8", errors="ignore").splitlines():
            if line.startswith("STR;"):
                cols = line.split(";")
                if len(cols) >= 5:
                    print(f"  {cols[1]:20s} | формат: {cols[3]} | {cols[2]}")
        print("Впишите нужный mountpoint в NTRIP_MOUNTPOINT и перезапустите скрипт.")
        sys.exit(0)

    first_line = first_chunk.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
    if "401" in first_line:
        sock.close()
        raise PermissionError("Ошибка 401: неверный логин или пароль.")
    if "200" not in first_line:
        sock.close()
        raise ConnectionError(f"Неожиданный ответ кастера: {first_line}")

    # Отделяем HTTP/ICY заголовок от первых байтов RTCM3
    if b"\r\n\r\n" in first_chunk[:256]:
        _, rtcm_tail = first_chunk.split(b"\r\n\r\n", 1)
    else:
        _, rtcm_tail = first_chunk.split(b"\r\n", 1)

    return sock, rtcm_tail


def main() -> None:
    port = choose_port()
    do_setup = input("Настроить UM982 (COM1 230400 / 20 Гц + COM3 GGA 1 Гц)? (y/Enter=нет): ").strip().lower()

    state = {"last_gga": None, "fix": "0", "sats": "0"}
    stop_event = threading.Event()
    total_rtcm_bytes = 0

    with serial.Serial(port, UM982_BAUD, timeout=0.2) as ser:
        if do_setup == "y":
            configure_um982(ser)

        reader_thread = threading.Thread(
            target=nmea_reader, args=(ser, state, stop_event), daemon=True
        )
        reader_thread.start()

        print(f"Подключаемся к {NTRIP_HOST}:{NTRIP_PORT}/{NTRIP_MOUNTPOINT} (остановка: Ctrl+C)...")

        try:
            while not stop_event.is_set():
                sock = None
                try:
                    sock, tail = connect_ntrip()
                    print("Подключено к NTRIP-кастеру. Поток RTCM3 пошёл в UM982.")
                    if tail:
                        ser.write(tail)
                        total_rtcm_bytes += len(tail)

                    last_gga_sent = 0.0
                    last_print = time.time()

                    while not stop_event.is_set():
                        now = time.time()
                        if state["last_gga"] and (now - last_gga_sent >= GGA_INTERVAL_S):
                            sock.sendall(state["last_gga"].encode("ascii"))
                            last_gga_sent = now

                        chunk = sock.recv(2048)
                        if not chunk:
                            raise ConnectionError("Кастер разорвал соединение.")

                        ser.write(chunk)
                        total_rtcm_bytes += len(chunk)

                        if now - last_print >= 2.0:
                            fix_label = FIX_NAMES.get(state["fix"], state["fix"])
                            gga_status = "GGA отправлен" if last_gga_sent > 0 else "ждём спутники для GGA"
                            print(
                                f"[RTCM] принято {total_rtcm_bytes / 1024:.1f} КБ | "
                                f"UM982: {fix_label}({state['fix']}) sats={state['sats']} | {gga_status}"
                            )
                            last_print = now

                except PermissionError as e:
                    print(e)
                    break
                except (socket.timeout, OSError, ConnectionError) as e:
                    print(f"Обрыв связи ({e}). Повтор через 3 сек...")
                    time.sleep(3.0)
                finally:
                    if sock:
                        sock.close()
        except KeyboardInterrupt:
            print("\nОстановлено пользователем.")
        finally:
            stop_event.set()
            reader_thread.join(timeout=1.0)


if __name__ == "__main__":
    main()


"""/opt/homebrew/bin/python3.12 /Users/persival/Desktop/stm32_gnss/ntrip_to_stm.py"""