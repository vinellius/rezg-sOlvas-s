import argparse
import math
import sqlite3
from datetime import datetime
from pathlib import Path

import serial


def save_second(connection, timestamp, totals, count):
    if not count:
        return

    connection.execute(
        """
        INSERT INTO readings (timestamp, ax, ay, az)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(timestamp) DO UPDATE SET
            ax = excluded.ax,
            ay = excluded.ay,
            az = excluded.az
        """,
        (timestamp.strftime("%Y-%m-%d %H:%M:%S"), *(value / count for value in totals)),
    )
    connection.commit()


def main():
    parser = argparse.ArgumentParser(description="Save one-second BMI160 averages to SQLite.")
    parser.add_argument("--port", default="COM5", help="Arduino serial port (default: COM5)")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate (default: 115200)")
    args = parser.parse_args()

    db_path = Path(__file__).resolve().with_name("readings.db")
    connection = sqlite3.connect(db_path, timeout=5)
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
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_readings_timestamp ON readings(timestamp)"
    )
    connection.commit()

    bucket = None
    totals = [0.0, 0.0, 0.0]
    count = 0
    try:
        with serial.Serial(args.port, args.baud, timeout=1) as ser:
            print(
                f"Reading {args.port} at {args.baud} baud; saving one-second averages "
                f"to {db_path}. Press Ctrl+C to stop."
            )
            while True:
                now = datetime.now().replace(microsecond=0)
                if bucket is None:
                    bucket = now
                elif now > bucket:
                    save_second(connection, bucket, totals, count)
                    bucket = now
                    totals = [0.0, 0.0, 0.0]
                    count = 0

                line = ser.readline().decode("utf-8", errors="replace").strip()
                parts = line.split(",")
                if len(parts) != 3:
                    continue

                try:
                    values = [float(value) for value in parts]
                except ValueError:
                    continue

                if not all(math.isfinite(value) for value in values):
                    continue

                totals = [total + value for total, value in zip(totals, values)]
                count += 1
    except KeyboardInterrupt:
        print("\nMeasurement stopped.")
    finally:
        save_second(connection, bucket, totals, count)
        connection.close()


if __name__ == "__main__":
    main()