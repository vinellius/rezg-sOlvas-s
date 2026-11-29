import argparse
import json
import math
import socket
import sqlite3
import statistics
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

RAW_KEEP_SECONDS = 60  # ennyi ideig őrizzük a nyers mintákat az élő grafikonhoz


def is_sensor_fault(sample):
    """Ha a BMI160 nem válaszol az I2C buszon, mindhárom tengely -1 (vagy 0)."""
    return list(sample) in ([-1, -1, -1], [0, 0, 0])


def open_database(db_path):
    connection = sqlite3.connect(db_path, timeout=5)
    connection.execute("PRAGMA journal_mode=WAL")  # a dashboard írás közben is olvashat
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS readings (
            timestamp TEXT PRIMARY KEY,
            ax REAL NOT NULL,
            ay REAL NOT NULL,
            az REAL NOT NULL
        )
        """
    )
    # vx, vy, vz: rezgés (szórás a másodperc átlaga körül, g). A régi sorokban NULL.
    columns = {row[1] for row in connection.execute("PRAGMA table_info(readings)")}
    for column in ("vx", "vy", "vz"):
        if column not in columns:
            connection.execute(f"ALTER TABLE readings ADD COLUMN {column} REAL")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS samples "
        "(t REAL NOT NULL, ax REAL NOT NULL, ay REAL NOT NULL, az REAL NOT NULL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS idx_samples_t ON samples(t)")
    connection.commit()
    return connection


def save_second(connection, timestamp, samples):
    if not samples:
        return

    axes = list(zip(*samples))
    means = [statistics.fmean(axis) for axis in axes]
    vibration = [statistics.pstdev(axis) for axis in axes]
    connection.execute(
        """
        INSERT OR REPLACE INTO readings (timestamp, ax, ay, az, vx, vy, vz)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (timestamp.strftime("%Y-%m-%d %H:%M:%S"), *means, *vibration),
    )
    connection.commit()


def save_samples(connection, rows):
    if not rows:
        return
    connection.executemany("INSERT INTO samples (t, ax, ay, az) VALUES (?, ?, ?, ?)", rows)
    connection.execute("DELETE FROM samples WHERE t < ?", (rows[-1][0] - RAW_KEEP_SECONDS,))
    connection.commit()


def main():
    parser = argparse.ArgumentParser(description="Save BMI160 data received over WiFi (UDP) to SQLite.")
    parser.add_argument("--host", default="0.0.0.0", help="Listen address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5005, help="UDP port (default: 5005)")
    parser.add_argument("--device", default=None, help="Only accept this device id (e.g. fan01)")
    parser.add_argument(
        "--divisor", type=float, default=16384.0,
        help="Raw LSB -> g divisor (BMI160 +-2g: 16384, default; +-4g: 8192)",
    )
    parser.add_argument(
        "--csv", default=None,
        help="Optional: also write every sample as 'YYYY-MM-DD HH:MM:SS.ffffff,ax,ay,az' to this file",
    )
    args = parser.parse_args()

    db_path = Path(__file__).resolve().with_name("readings.db")
    connection = open_database(db_path)

    csv_file = open(args.csv, "a", encoding="utf-8", buffering=1) if args.csv else None

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    sock.settimeout(1)  # így a Ctrl+C és a másodperc-váltás adat nélkül is működik

    bucket = None
    second = []  # az aktuális másodperc mintái
    last_device_t = {}  # eszközönként az előző csomag "t" mezője (ms)
    periods = {}  # eszközönként a legutóbb mért mintavételi idők (s)
    faulty = set()  # a jelenleg hibás szenzorú eszközök
    try:
        print(
            f"Listening on UDP {args.host}:{args.port}; saving one-second statistics "
            f"to {db_path}. Press Ctrl+C to stop."
        )
        while True:
            try:
                data, _addr = sock.recvfrom(65535)
            except socket.timeout:
                data = None
            arrival = datetime.now()

            now = arrival.replace(microsecond=0)
            if bucket is None:
                bucket = now
            elif now > bucket:
                save_second(connection, bucket, second)
                bucket = now
                second = []
            if data is None:
                continue

            try:
                packet = json.loads(data.decode("utf-8", errors="replace"))
                device = str(packet.get("id"))
                if args.device and device != args.device:
                    continue
                samples = packet["a"]
                n = len(samples)
                period = 1 / float(packet.get("fs", 200))
            except (ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError):
                continue

            # A névleges "fs" helyett a csomagok közti időből mérjük a valódi mintavételt
            # (a medián az elveszett csomagokat is kiszűri).
            device_t = packet.get("t")
            if n and isinstance(device_t, (int, float)):
                history = periods.setdefault(device, deque(maxlen=21))
                previous = last_device_t.get(device)
                if previous is not None and device_t > previous:
                    history.append((device_t - previous) / 1000 / n)
                last_device_t[device] = device_t
                if history:
                    period = statistics.median(history)

            raw_rows = []
            for i, sample in enumerate(samples):
                try:
                    values = [float(value) / args.divisor for value in sample]
                except (ValueError, TypeError):
                    continue
                if len(values) != 3 or not all(math.isfinite(v) for v in values):
                    continue

                # a hibás minta a "samples" táblába bekerül (a dashboard ebből jelzi a hibát),
                # de a statisztikába és a CSV-be nem
                fault = is_sensor_fault(sample)
                if fault != (device in faulty):
                    faulty.symmetric_difference_update({device})
                    state = "SENSOR NOT RESPONDING - check wiring/power, then reset the ESP32"
                    print(f"{arrival:%H:%M:%S} {device}: {state if fault else 'sensor OK again'}", flush=True)

                # a csomag utolsó mintája = érkezés ideje, a többi a mintavételi idő szerint visszaszámolva
                ts = arrival - timedelta(seconds=(n - 1 - i) * period)
                raw_rows.append((ts.timestamp(), *values))
                if fault:
                    continue
                second.append(values)

                if csv_file:
                    csv_file.write(
                        f"{ts.strftime('%Y-%m-%d %H:%M:%S.%f')},{values[0]:.5f},{values[1]:.5f},{values[2]:.5f}\n"
                    )
            save_samples(connection, raw_rows)
    except KeyboardInterrupt:
        print("\nMeasurement stopped.")
    finally:
        save_second(connection, bucket, second)
        connection.close()
        sock.close()
        if csv_file:
            csv_file.close()


if __name__ == "__main__":
    main()
