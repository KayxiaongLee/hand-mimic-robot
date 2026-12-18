// Robot hand servo controller for an ESP32-WROOM-32E development board (Phase 3).
// (The first board, an ESP32-CAM, turned out to be dead and was replaced.)
//
// The ESP32 makes its own Wi-Fi network (name and password in wifi_config.h).
// The laptop joins it and sends servo positions over UDP; the ESP32 passes them
// to the PCA9685 servo board over I2C.
//
// Wiring, ESP32 board -> PCA9685 6-pin header:
//   GND    -> GND
//   3V3    -> VCC   (must be 3.3 V: the PCA9685 pulls SDA/SCL up to VCC, and 5 V damages the ESP32)
//   GPIO21 -> SDA   (often labelled D21 or just 21)
//   GPIO22 -> SCL   (often labelled D22 or just 22)
// The ESP32 board is powered through its own USB cable. Do not connect it to V+.
//
// Messages (plain text, UDP port 4210):
//   "PING"            -> replies "PONG robot-hand 1"
//   "S p0 p1 ... p15" -> pulse width in microseconds for each of the 16 channels;
//                        0 switches that channel off (servo goes limp).
//                        Widths outside 500..2500 are treated as 0.
// Safety: if no "S" message arrives for 1 second, every channel is switched off.
//
// Blue LED on the board (GPIO2, on most ESP32 development boards): slow blink =
// waiting for the laptop, steady = receiving positions, fast blink = cannot find
// the PCA9685 (check wiring). The red LED next to it is just the power light.
//
// Board in Arduino: "ESP32 Dev Module" (esp32:esp32:esp32).

#include <WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>

#include "wifi_config.h"  // ROBOT_WIFI_NAME, ROBOT_WIFI_PASSWORD

const int UDP_PORT = 4210;
const int PIN_SDA = 21;
const int PIN_SCL = 22;
const int PIN_STATUS_LED = 2;  // blue LED, on when HIGH
const uint8_t PCA9685_ADDRESS = 0x40;
const int CHANNELS = 16;
const int MIN_PULSE_US = 500;
const int MAX_PULSE_US = 2500;
const unsigned long FAILSAFE_MS = 1000;

WiFiUDP udp;
bool pcaFound = false;
bool outputsOn = false;
unsigned long lastCommandMs = 0;
int currentPulse[CHANNELS] = {0};

// --- PCA9685 ------------------------------------------------------------------

bool pcaWrite(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(PCA9685_ADDRESS);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool pcaBegin() {
  // Sleep, set 50 Hz, wake with register auto-increment.
  // Prescale = round(25 MHz / (4096 * 50 Hz)) - 1 = 121.
  if (!pcaWrite(0x00, 0x10)) return false;  // MODE1: sleep
  pcaWrite(0xFE, 121);                       // PRESCALE
  pcaWrite(0x01, 0x04);                      // MODE2: totem-pole outputs
  pcaWrite(0x00, 0x20);                      // MODE1: wake, auto-increment
  delay(5);
  pcaWrite(0x00, 0xA0);                      // MODE1: restart PWM
  return true;
}

void pcaSetPulse(int channel, int pulseUs) {
  uint16_t on = 0, off;
  if (pulseUs <= 0) {
    off = 0x1000;  // "full off" bit: no pulses, servo goes limp
  } else {
    off = (uint16_t)((uint32_t)pulseUs * 4096 / 20000);  // 20 ms period at 50 Hz
  }
  Wire.beginTransmission(PCA9685_ADDRESS);
  Wire.write(0x06 + 4 * channel);
  Wire.write(on & 0xFF);
  Wire.write(on >> 8);
  Wire.write(off & 0xFF);
  Wire.write(off >> 8);
  Wire.endTransmission();
  currentPulse[channel] = pulseUs;
}

void allOff() {
  for (int ch = 0; ch < CHANNELS; ch++) pcaSetPulse(ch, 0);
  outputsOn = false;
}

// --- Messages -------------------------------------------------------------------

void handleSetMessage(char *text) {
  // text points just after the leading "S".
  char *p = text;
  for (int ch = 0; ch < CHANNELS; ch++) {
    char *end;
    long value = strtol(p, &end, 10);
    if (end == p) return;  // fewer than 16 numbers: ignore the whole message
    p = end;
    if (value < MIN_PULSE_US || value > MAX_PULSE_US) value = 0;
    if (value != currentPulse[ch]) pcaSetPulse(ch, (int)value);
  }
  lastCommandMs = millis();
  outputsOn = true;
}

void handlePacket() {
  int size = udp.parsePacket();
  if (size <= 0) return;
  char buf[160];
  int n = udp.read(buf, sizeof(buf) - 1);
  if (n <= 0) return;
  buf[n] = '\0';
  if (strncmp(buf, "PING", 4) == 0) {
    udp.beginPacket(udp.remoteIP(), udp.remotePort());
    udp.print(pcaFound ? "PONG robot-hand 1" : "PONG robot-hand 1 NO-PCA9685");
    udp.endPacket();
  } else if (buf[0] == 'S' && pcaFound) {
    handleSetMessage(buf + 1);
  }
}

// --- Main -----------------------------------------------------------------------

void updateLed() {
  unsigned long now = millis();
  bool on;
  if (!pcaFound) on = (now / 100) % 2;               // fast blink: servo board missing
  else if (outputsOn) on = true;                     // steady: receiving positions
  else on = (now / 500) % 2;                         // slow blink: waiting
  digitalWrite(PIN_STATUS_LED, on ? HIGH : LOW);
}

void setup() {
  pinMode(PIN_STATUS_LED, OUTPUT);
  Serial.begin(115200);

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  pcaFound = pcaBegin();
  if (pcaFound) allOff();
  Serial.println(pcaFound ? "PCA9685 found" : "PCA9685 NOT found: check GND/VCC/SDA/SCL wiring");

  WiFi.mode(WIFI_AP);
  WiFi.setTxPower(WIFI_POWER_11dBm);  // lower power draw; the laptop is close by
  WiFi.softAP(ROBOT_WIFI_NAME, ROBOT_WIFI_PASSWORD);
  udp.begin(UDP_PORT);
  Serial.print("Wi-Fi network: ");
  Serial.print(ROBOT_WIFI_NAME);
  Serial.print("  address: ");
  Serial.println(WiFi.softAPIP());
}

void loop() {
  handlePacket();
  if (outputsOn && millis() - lastCommandMs > FAILSAFE_MS) {
    allOff();
    Serial.println("No positions for 1 s: all servos off");
  }
  if (!pcaFound) {
    static unsigned long lastRetry = 0;
    if (millis() - lastRetry > 2000) {  // keep looking, in case it was wired after power-up
      lastRetry = millis();
      pcaFound = pcaBegin();
      if (pcaFound) allOff();
    }
  }
  updateLed();
  delay(1);
}
