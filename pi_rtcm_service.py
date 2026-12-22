#!/usr/bin/env python3
import argparse
import base64
import socket
import sys
import threading
import time
import serial
from serial.tools import list_ports

NTRIP_HOST = "rtcm.smartnetrtk.ru"
NTRIP_PORT = 8007
NTRIP_MOUNTPOINT = ""  # пусто -> интерактивный выбор из SOURCETABLE
NTRIP_USER = "fenerllil"
NTRIP_PASS = "SevaLexa"

UM982_BAUD = 230400
FIX_NAMES = {"0": "NO_FIX", "1": "SINGLE", "2": "DGPS", "4": "RTK_FIX", "5": "RTK_FLOAT"}


def fetch_mounts(host: str, port: int, user: str, password: str) -> list[tuple[str, str, str]]:
    auth = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    req = (
        "GET / HTTP/1.0\r\n"
        "User-Agent: NTRIP PythonUM982/1.0\r\n"
        f"Authorization: Basic {auth}\r\n\r\n"
    ).encode("ascii")
    mounts = []
    with socket.create_connection((host, port), timeout=10.0) as sock:
        sock.settimeout(2.0)
        sock.sendall(req)
        chunks = []
        while True:
            try:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
            except socket.timeout:
                break
    for line in b"".join(chunks).decode("utf-8", errors="ignore").splitlines():
        if line.startswith("STR;"):
            cols = line.split(";")
            if len(cols) >= 3 and cols[1].strip():
                mounts.append((cols[1].strip(), cols[3].strip() if len(cols) > 3 else "", cols[2].strip()))
    return mounts


def choose_mountpoint(args: argparse.Namespace) -> str:
    if args.mountpoint:
        return args.mountpoint.lstrip("/")
    mounts = fetch_mounts(args.host, args.port, args.user, args.password)
    if not mounts or not sys.stdin.isatty():
        print("Укажите --mountpoint для неинтерактивного запуска.", file=sys.stderr)
        sys.exit(1)
    print("\n=== Доступные Mountpoint ===")
    for i, (mp, fmt, ident) in enumerate(mounts):
        print(f"  [{i}] {mp:20s} | {fmt:10s} | {ident}")
    while True:
        choice = input("Номер или имя mountpoint: ").strip()
        if choice.isdigit() and 0 <= int(choice) < len(mounts):
            return mounts[int(choice)][0]
        if choice:
            return choice.lstrip("/")


def choose_port(explicit: str) -> str:
    if explicit:
        return explicit
    for candidate in ("/dev/serial0", "/dev/ttyAMA0"):
        try:
            with serial.Serial(candidate, 9600, timeout=0.1):
                return candidate
        except OSError:
            pass
    ports = [p.device for p in list_ports.comports() if "Bluetooth" not in p.device]
    if not ports:
        sys.exit("UART-порт не найден.")
    return ports[0]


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


def connect_ntrip(host: str, port: int, mp: str, user: str, password: str) -> tuple[socket.socket, bytes]:
    auth = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    req = (
        f"GET /{mp} HTTP/1.0\r\n"
        "User-Agent: NTRIP PythonUM982/1.0\r\n"
        f"Authorization: Basic {auth}\r\n\r\n"
    ).encode("ascii")
    sock = socket.create_connection((host, port), timeout=10.0)
    sock.settimeout(10.0)
    sock.sendall(req)
    first = sock.recv(4096)
    if not first or first.startswith(b"SOURCETABLE"):
        sock.close()
        raise ConnectionError("Поток не получен (проверьте mountpoint).")
    first_line = first.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
    if "401" in first_line:
        sock.close()
        raise PermissionError("Ошибка 401: неверный логин/пароль.")
    if "200" not in first_line:
        sock.close()
        raise ConnectionError(f"Ответ кастера: {first_line}")
    tail = first.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in first[:512] else b""
    return sock, tail


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=NTRIP_HOST)
    p.add_argument("--port", type=int, default=NTRIP_PORT)
    p.add_argument("--mountpoint", default=NTRIP_MOUNTPOINT)
    p.add_argument("--list-mounts", action="store_true")
    p.add_argument("--user", default=NTRIP_USER)
    p.add_argument("--password", default=NTRIP_PASS)
    p.add_argument("--device", default="/dev/serial0")
    p.add_argument("--baud", type=int, default=UM982_BAUD)
    args = p.parse_args()

    if args.list_mounts:
        for mp, fmt, ident in fetch_mounts(args.host, args.port, args.user, args.password):
            print(f"{mp}\t{fmt}\t{ident}")
        return

    mp = choose_mountpoint(args)
    port = choose_port(args.device)
    state = {"fix": "0", "sats": "0"}
    stop_event = threading.Event()
    total_bytes = 0

    with serial.Serial(port, args.baud, timeout=0.2, write_timeout=1.0) as ser:
        reader = threading.Thread(target=nmea_reader, args=(ser, state, stop_event), daemon=True)
        reader.start()
        print(f"[START] {args.host}:{args.port}/{mp} -> {port} @ {args.baud} (config untouched, NMEA uplink OFF)", flush=True)
        try:
            while not stop_event.is_set():
                sock = None
                try:
                    sock, tail = connect_ntrip(args.host, args.port, mp, args.user, args.password)
                    if tail:
                        ser.write(tail)
                        total_bytes += len(tail)
                    last_print = time.monotonic()
                    while not stop_event.is_set():
                        chunk = sock.recv(2048)
                        if not chunk:
                            raise ConnectionError("EOF")
                        ser.write(chunk)
                        total_bytes += len(chunk)
                        now = time.monotonic()
                        if now - last_print >= 2.0:
                            fix = FIX_NAMES.get(state["fix"], state["fix"])
                            print(f"[RTCM] {total_bytes/1024:.1f} KB | {fix}({state['fix']}) sats={state['sats']}", flush=True)
                            last_print = now
                except PermissionError as e:
                    print(e, flush=True)
                    break
                except (socket.timeout, OSError, ConnectionError) as e:
                    print(f"[WARN] {e}, повтор через 3с", flush=True)
                    time.sleep(3.0)
                finally:
                    if sock:
                        sock.close()
        except KeyboardInterrupt:
            pass
        finally:
            stop_event.set()
            reader.join(timeout=1.0)


if __name__ == "__main__":
    main()