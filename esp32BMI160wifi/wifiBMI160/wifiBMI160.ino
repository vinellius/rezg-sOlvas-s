// FaileD – ESP32 + BMI160, adatküldés WiFin (UDP, JSON)
// Könyvtár: DFRobot_BMI160 (ugyanaz, amit eddig is használtál)
#include <WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>
#include <DFRobot_BMI160.h>
#include "secrets.h"

// ---- BEÁLLÍTÁSOK ----
const uint16_t PC_PORT = 5005;
const char* DEVICE_ID = "fan01";           // ventilátor azonosító (fan01..fan06)

const int8_t I2C_ADDR = 0x69;              // ugyanaz, mint a régi vázlatban

const int SAMPLE_RATE_HZ = 100;            // a DFRobot könyvtár alap ODR-je 100 Hz
const int BATCH_SIZE     = 25;             // ennyi minta megy egy csomagban (0,25 s)
// ---------------------

DFRobot_BMI160 bmi160;
WiFiUDP udp;
int16_t buf[BATCH_SIZE][3];
int idx = 0;
unsigned long lastMicros = 0;
const unsigned long PERIOD_US = 1000000UL / SAMPLE_RATE_HZ;

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);                    // alacsonyabb késleltetés
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("WiFi csatlakozas");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.print("\nIP: ");
  Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  delay(5);

  if (bmi160.softReset() != BMI160_OK) {
    Serial.println("reset false");
    while (1);
  }
  if (bmi160.I2cInit(I2C_ADDR) != BMI160_OK) {
    Serial.println("init false");
    while (1);
  }
  Wire.setClock(400000);

  connectWiFi();
  lastMicros = micros();
}

void sendBatch() {
  // {"id":"fan01","t":12345,"fs":100,"a":[[x,y,z],...]}   (nyers LSB, 16384 LSB = 1 g)
  String msg;
  msg.reserve(BATCH_SIZE * 24 + 64);
  msg += "{\"id\":\"";
  msg += DEVICE_ID;
  msg += "\",\"t\":";
  msg += millis();
  msg += ",\"fs\":";
  msg += SAMPLE_RATE_HZ;
  msg += ",\"a\":[";
  for (int i = 0; i < BATCH_SIZE; i++) {
    if (i) msg += ",";
    msg += "[";
    msg += buf[i][0]; msg += ",";
    msg += buf[i][1]; msg += ",";
    msg += buf[i][2];
    msg += "]";
  }
  msg += "]}";

  udp.beginPacket(PC_IP, PC_PORT);
  udp.print(msg);
  udp.endPacket();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
    lastMicros = micros();
  }

  unsigned long now = micros();
  if (now - lastMicros >= PERIOD_US) {
    lastMicros += PERIOD_US;

    int16_t accelGyro[6] = {0};
    if (bmi160.getAccelGyroData(accelGyro) != BMI160_OK) {
      return;                              // hibás olvasás: kihagyjuk
    }
    // a [0..2] a gyro, a [3..5] a gyorsulásmérő (mint a régi vázlatban)
    buf[idx][0] = accelGyro[3];
    buf[idx][1] = accelGyro[4];
    buf[idx][2] = accelGyro[5];
    if (++idx >= BATCH_SIZE) {
      sendBatch();
      idx = 0;
    }
  }
}