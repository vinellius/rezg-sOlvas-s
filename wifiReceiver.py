"""FaileD – WiFi (UDP) vevő a soros port olvasás helyett.

Használat a főprogramban:
    from wifi_receiver import SensorReceiver
    rx = SensorReceiver(port=5005)
    rx.start()
    ...
    pkt = rx.get(timeout=1)   # dict: id, t, fs, a (lista [x,y,z]), rms, recv_time
"""
import json
import queue
import socket
import threading
import time

import numpy as np

# BMI160 ±2 g tartomány (a DFRobot könyvtár alapértéke): 16384 LSB/g
LSB_PER_G = 16384.0


class SensorReceiver:
    def __init__(self, host="0.0.0.0", port=5005):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(1.0)
        self.q = queue.Queue(maxsize=1000)
        self._running = False
        self._thread = None

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
        self.sock.close()

    def get(self, timeout=None):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def _loop(self):
        while self._running:
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                pkt = json.loads(data.decode("utf-8"))
                acc = np.array(pkt["a"], dtype=float) / LSB_PER_G   # g
                acc -= acc.mean(axis=0)                             # DC (gravitáció) levonása
                pkt["rms"] = float(np.sqrt((acc ** 2).sum(axis=1).mean()))
                pkt["recv_time"] = time.time()
                pkt["src"] = addr[0]
                self.q.put_nowait(pkt)
            except (ValueError, KeyError, queue.Full):
                continue  # hibás vagy túl sok csomag: eldobjuk


if __name__ == "__main__":
    rx = SensorReceiver()
    rx.start()
    print("Várakozás adatra az 5005-ös UDP porton...")
    try:
        while True:
            p = rx.get(timeout=2)
            if p:
                print(f"{p['id']}  RMS={p['rms']:.4f} g  ({len(p['a'])} minta, {p['src']})")
    except KeyboardInterrupt:
        rx.stop()