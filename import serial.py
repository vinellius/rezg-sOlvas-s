import serial
import csv
from datetime import datetime

ser = serial.Serial("COM4", 115200)

with open("rezges2.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["timestamp", "ax", "ay", "az"])

    try:
        while True:
            line = ser.readline().decode().strip()

            try:
                ax, ay, az = line.split(",")

                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")

                writer.writerow([timestamp, ax, ay, az])
                f.flush()

            except ValueError:
                pass

    except KeyboardInterrupt:
        print("Mérés leállítva.")