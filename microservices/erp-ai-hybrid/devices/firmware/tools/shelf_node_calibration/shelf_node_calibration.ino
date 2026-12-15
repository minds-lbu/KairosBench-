/*
 * shelf_node_calibration — bring-up and calibration for a smart-shelf node.
 *
 * Implements the calibration protocol in docs/iot/hardware.md §4 and prints the
 * result as the YAML block that belongs in
 * devices/registry/calibration/<device_id>.yaml.
 *
 * This is a throwaway bench tool, deliberately separate from the node firmware in
 * devices/firmware/shelf-node/. It runs no WiFi and no MQTT, so it can disable
 * interrupts around the HX711 bit-bang and take long, undisturbed averages — which
 * the real firmware cannot, because it has a radio to service.
 *
 * No libraries to install: the HX711 driver below is ~30 lines of shift register.
 *
 * WIRING (docs/iot/hardware.md §3)
 *   HX711 DT  -> GPIO 16
 *   HX711 SCK -> GPIO 4
 *   HX711 VCC -> 3V3, GND -> GND
 *
 * MECHANICS — read hardware.md §4 first. A straight-bar load cell must be mounted
 * with one end rigidly fixed and the other free, on spacers so neither end touches
 * the base. Bolted flat to a surface it measures nothing useful, and no amount of
 * calibration rescues that.
 *
 * PROTOCOL
 *   1. Power on and WAIT 30 MINUTES. The amplifier drifts until it reaches thermal
 *      steady state, and a tare taken cold is wrong by more than the discrepancies
 *      this rig is built to detect.
 *   2. t            empty platform -> offset
 *   3. c <grams>    known mass     -> scale
 *   4. v <grams>    second mass    -> verification error (remount if > 1 %)
 *   5. u 10         ten items one at a time -> unit mass mean and SD
 *   6. y            print the YAML block
 *
 * The unit-mass SD is not bookkeeping: it is the floor on how small a divergence is
 * physically detectable, so it bounds every C0/C1 accuracy claim the study makes.
 */

#include <Arduino.h>

// ---------------------------------------------------------------- wiring

static const int PIN_HX711_DT  = 16;
static const int PIN_HX711_SCK = 4;

// ---------------------------------------------------------------- tuning

static const uint32_t HX711_READY_TIMEOUT_MS = 1000;
static const uint32_t DEFAULT_WINDOW_S       = 60;   // hardware.md §4 steps 2-3
static const uint32_t DEFAULT_ITEM_WINDOW_S  = 5;    // per item in unit-mass mode

// ---------------------------------------------------------------- state

struct Calibration {
  double offsetRaw       = 0;    // raw mean, empty platform
  double scaleRawPerGram = 0;    // (raw - offset) / grams
  bool   tared           = false;
  bool   scaled          = false;
};

struct Verification {
  bool   done      = false;
  double knownG    = 0;
  double measuredG = 0;
  double errorPct  = 0;
};

struct UnitMass {
  bool   done   = false;
  double meanG  = 0;
  double sdG    = 0;
  int    n      = 0;
};

static Calibration  cal;
static Verification ver;
static UnitMass     unitMass;

static uint32_t windowSeconds     = DEFAULT_WINDOW_S;
static uint32_t itemWindowSeconds = DEFAULT_ITEM_WINDOW_S;
static String   deviceId          = "shelf-a1";

// ---------------------------------------------------------------- HX711

static bool hx711Ready() { return digitalRead(PIN_HX711_DT) == LOW; }

static bool hx711WaitReady(uint32_t timeoutMs) {
  uint32_t start = millis();
  while (!hx711Ready()) {
    if (millis() - start > timeoutMs) return false;
    delay(1);
  }
  return true;
}

/*
 * One conversion, channel A at gain 128. The HX711 pulls DT low when a sample is
 * ready, then shifts out 24 bits MSB-first on each SCK rising edge; a 25th pulse
 * selects the next channel/gain.
 *
 * Interrupts are disabled for the ~100 us of the shift because a preempted read
 * returns a plausible but wrong number. Safe here only because this sketch has no
 * radio to starve — see the node firmware for how the same read is guarded there.
 */
static bool hx711Read(int32_t &out) {
  if (!hx711WaitReady(HX711_READY_TIMEOUT_MS)) return false;

  uint32_t value = 0;
  noInterrupts();
  for (int i = 0; i < 24; i++) {
    digitalWrite(PIN_HX711_SCK, HIGH);
    delayMicroseconds(1);
    value = (value << 1) | (digitalRead(PIN_HX711_DT) == HIGH ? 1UL : 0UL);
    digitalWrite(PIN_HX711_SCK, LOW);
    delayMicroseconds(1);
  }
  digitalWrite(PIN_HX711_SCK, HIGH);   // 25th pulse -> channel A, gain 128
  delayMicroseconds(1);
  digitalWrite(PIN_HX711_SCK, LOW);
  delayMicroseconds(1);
  interrupts();

  if (value & 0x800000UL) value |= 0xFF000000UL;   // sign-extend 24-bit two's complement
  out = (int32_t) value;
  return true;
}

// ---------------------------------------------------------------- sampling

struct Stats {
  double   mean = 0;
  double   sd   = 0;
  uint32_t n    = 0;
  bool     ok   = false;
};

/* Welford's online mean/variance — stable over the ~600 samples a 60 s window gives. */
static Stats sampleFor(uint32_t seconds) {
  Stats s;
  uint32_t start = millis();
  double   m2    = 0;
  int32_t  raw;

  while (millis() - start < seconds * 1000UL) {
    if (!hx711Read(raw)) {
      Serial.println();
      Serial.println("! HX711 not responding — check DT/SCK wiring and 3V3 power.");
      return s;
    }
    s.n++;
    double delta = raw - s.mean;
    s.mean += delta / s.n;
    m2     += delta * (raw - s.mean);
    if (s.n % 50 == 0) Serial.print('.');
  }
  Serial.println();
  s.sd = s.n > 1 ? sqrt(m2 / (s.n - 1)) : 0.0;
  s.ok = s.n > 0;
  return s;
}

static bool toGrams(double raw, double &grams) {
  if (!cal.scaled) return false;
  grams = (raw - cal.offsetRaw) / cal.scaleRawPerGram;
  return true;
}

// ---------------------------------------------------------------- console

static String inputBuffer;

/* Non-blocking line reader. Returns true once a complete line is available. */
static bool readLine(String &out) {
  while (Serial.available()) {
    char c = (char) Serial.read();
    if (c == '\n' || c == '\r') {
      if (inputBuffer.length() == 0) continue;
      out = inputBuffer;
      inputBuffer = "";
      out.trim();
      return true;
    }
    inputBuffer += c;
  }
  return false;
}

/* Blocks until the operator presses enter. Returns false if they typed q to abort. */
static bool waitForEnter() {
  inputBuffer = "";
  for (;;) {
    if (Serial.available()) {
      char c = (char) Serial.read();
      if (c == 'q' || c == 'Q') return false;
      if (c == '\n' || c == '\r') return true;
    }
    delay(5);
  }
}

static void printHelp() {
  Serial.println();
  Serial.println("commands");
  Serial.println("  t             tare: average an empty platform -> offset");
  Serial.println("  c <grams>     calibrate with a known mass on the platform -> scale");
  Serial.println("  v <grams>     verify with a SECOND known mass -> error %");
  Serial.println("  u <count>     unit mass: weigh items one at a time -> mean + SD");
  Serial.println("  w             stream weight (send q to stop)");
  Serial.println("  r             one raw reading");
  Serial.println("  s             show current constants");
  Serial.println("  y             print the registry YAML block");
  Serial.println("  n <seconds>   averaging window, default 60 (hardware.md §4)");
  Serial.println("  i <seconds>   per-item window for unit mass, default 5");
  Serial.println("  d <id>        device id, default shelf-a1");
  Serial.println("  h             this help");
  Serial.println();
}

static void showConstants() {
  Serial.println();
  Serial.print("device_id          "); Serial.println(deviceId);
  Serial.print("averaging window   "); Serial.print(windowSeconds); Serial.println(" s");
  Serial.print("offset_raw         ");
  if (cal.tared) Serial.println(cal.offsetRaw, 1); else Serial.println("(not tared)");
  Serial.print("scale_raw_per_gram ");
  if (cal.scaled) Serial.println(cal.scaleRawPerGram, 4); else Serial.println("(not calibrated)");
  if (ver.done) {
    Serial.print("verification       ");
    Serial.print(ver.measuredG, 2); Serial.print(" g vs ");
    Serial.print(ver.knownG, 2);    Serial.print(" g -> ");
    Serial.print(ver.errorPct, 3);  Serial.println(" % error");
  }
  if (unitMass.done) {
    Serial.print("unit_mass          ");
    Serial.print(unitMass.meanG, 3); Serial.print(" g SD ");
    Serial.print(unitMass.sdG, 3);   Serial.print(" g over n=");
    Serial.println(unitMass.n);
  }
  Serial.println();
}

// ---------------------------------------------------------------- commands

static void doTare() {
  Serial.print("taring over "); Serial.print(windowSeconds);
  Serial.println(" s — platform must be EMPTY and still");
  Stats s = sampleFor(windowSeconds);
  if (!s.ok) return;
  cal.offsetRaw = s.mean;
  cal.tared = true;
  Serial.print("offset_raw = "); Serial.print(s.mean, 1);
  Serial.print("   (raw SD "); Serial.print(s.sd, 1);
  Serial.print(" over n="); Serial.print(s.n); Serial.println(")");
  Serial.println("A large raw SD here means mechanical noise or a loose mount, not a bad tare.");
}

static void doCalibrate(double knownGrams) {
  if (!cal.tared)        { Serial.println("! tare first (t)"); return; }
  if (knownGrams <= 0)   { Serial.println("! usage: c <grams>, e.g. c 500"); return; }

  Serial.print("place "); Serial.print(knownGrams, 1);
  Serial.print(" g on the platform, then averaging over "); Serial.print(windowSeconds);
  Serial.println(" s");
  Stats s = sampleFor(windowSeconds);
  if (!s.ok) return;

  double span = s.mean - cal.offsetRaw;
  if (fabs(span) < 1.0) {
    Serial.println("! no measurable span — is the mass on the platform, and is the cell mounted free at one end?");
    return;
  }
  cal.scaleRawPerGram = span / knownGrams;
  cal.scaled = true;
  Serial.print("scale_raw_per_gram = "); Serial.println(cal.scaleRawPerGram, 4);
  Serial.println("Now verify with a DIFFERENT known mass: v <grams>");
}

static void doVerify(double knownGrams) {
  if (!cal.scaled)      { Serial.println("! calibrate first (c <grams>)"); return; }
  if (knownGrams <= 0)  { Serial.println("! usage: v <grams>"); return; }

  Serial.print("place "); Serial.print(knownGrams, 1); Serial.println(" g on the platform");
  Stats s = sampleFor(windowSeconds);
  if (!s.ok) return;

  double measured = 0;
  toGrams(s.mean, measured);
  ver.done      = true;
  ver.knownG    = knownGrams;
  ver.measuredG = measured;
  ver.errorPct  = fabs(measured - knownGrams) / knownGrams * 100.0;

  Serial.print("measured "); Serial.print(measured, 2);
  Serial.print(" g -> error "); Serial.print(ver.errorPct, 3); Serial.println(" %");
  if (ver.errorPct > 1.0) {
    Serial.println("! over 1 % — remount the cell and repeat (hardware.md §4 step 4).");
    Serial.println("  Non-linearity this large is almost always mechanical, not electrical.");
  } else {
    Serial.println("within 1 % — good.");
  }
}

static void doUnitMass(int count) {
  if (!cal.scaled)  { Serial.println("! calibrate first (c <grams>)"); return; }
  if (count < 2)    { Serial.println("! usage: u <count>, e.g. u 10"); return; }

  double mean = 0, m2 = 0;
  int n = 0;

  Serial.print("weighing "); Serial.print(count);
  Serial.println(" items individually — q at any prompt aborts");
  for (int i = 1; i <= count; i++) {
    Serial.print("item "); Serial.print(i); Serial.print('/'); Serial.print(count);
    Serial.println(": place it ALONE on the platform, then press enter");
    if (!waitForEnter()) { Serial.println("aborted"); return; }

    Stats s = sampleFor(itemWindowSeconds);
    if (!s.ok) return;
    double grams = 0;
    toGrams(s.mean, grams);

    n++;
    double delta = grams - mean;
    mean += delta / n;
    m2   += delta * (grams - mean);
    Serial.print("  -> "); Serial.print(grams, 3); Serial.println(" g");
  }

  unitMass.done  = true;
  unitMass.meanG = mean;
  unitMass.sdG   = n > 1 ? sqrt(m2 / (n - 1)) : 0.0;
  unitMass.n     = n;

  Serial.println();
  Serial.print("unit_mass mean "); Serial.print(mean, 3);
  Serial.print(" g, SD ");         Serial.print(unitMass.sdG, 3);
  Serial.print(" g, n=");          Serial.println(n);
  Serial.println("Set IOT_UNIT_MASS_G to the mean. The SD is the smallest divergence this");
  Serial.println("shelf can physically resolve — quote it in the threats to validity.");
}

static void doStream() {
  Serial.println("streaming — send q to stop");
  for (;;) {
    if (Serial.available()) {
      char c = (char) Serial.read();
      if (c == 'q' || c == 'Q') { Serial.println("stopped"); return; }
    }
    int32_t raw;
    if (!hx711Read(raw)) { Serial.println("! HX711 not responding"); return; }
    Serial.print("raw "); Serial.print(raw);
    double grams = 0;
    if (toGrams(raw, grams)) {
      Serial.print("   ");     Serial.print(grams, 1); Serial.print(" g");
      if (unitMass.done && unitMass.meanG > 0) {
        Serial.print("   ~"); Serial.print(grams / unitMass.meanG, 2); Serial.print(" units");
      }
    } else {
      Serial.print("   (uncalibrated)");
    }
    Serial.println();
    delay(500);
  }
}

static void doPrintYaml() {
  if (!cal.scaled) { Serial.println("! nothing to write yet — tare and calibrate first"); return; }

  Serial.println();
  Serial.println("# ---- devices/registry/calibration/" + deviceId + ".yaml ----");
  Serial.println("device_id: " + deviceId);
  Serial.println("method: two-point-hx711");
  Serial.println("# no RTC on this sketch — fill in from your own clock, UTC");
  Serial.println("calibrated_at: \"YYYY-MM-DDTHH:MM:SSZ\"");
  Serial.println("ambient_c: null        # record from a thermometer (hardware.md §4 step 6)");
  Serial.println("hx711:");
  Serial.print  ("  offset_raw: ");         Serial.println(cal.offsetRaw, 1);
  Serial.print  ("  scale_raw_per_gram: "); Serial.println(cal.scaleRawPerGram, 4);
  Serial.print  ("  sample_window_s: ");    Serial.println(windowSeconds);
  if (ver.done) {
    Serial.println("verification:");
    Serial.print("  known_mass_g: "); Serial.println(ver.knownG, 2);
    Serial.print("  measured_g: ");   Serial.println(ver.measuredG, 2);
    Serial.print("  error_pct: ");    Serial.println(ver.errorPct, 3);
  }
  if (unitMass.done) {
    Serial.println("unit_mass:");
    Serial.print("  mean_g: "); Serial.println(unitMass.meanG, 3);
    Serial.print("  sd_g: ");   Serial.println(unitMass.sdG, 3);
    Serial.print("  n: ");      Serial.println(unitMass.n);
  }
  Serial.println("# ---- end ----");
  Serial.println();
}

// ---------------------------------------------------------------- dispatch

static void handle(const String &line) {
  if (line.length() == 0) return;
  char cmd = line.charAt(0);
  String arg = line.length() > 1 ? line.substring(1) : String("");
  arg.trim();

  switch (cmd) {
    case 't': doTare();                    break;
    case 'c': doCalibrate(arg.toDouble()); break;
    case 'v': doVerify(arg.toDouble());    break;
    case 'u': doUnitMass(arg.toInt());     break;
    case 'w': doStream();                  break;
    case 's': showConstants();             break;
    case 'y': doPrintYaml();               break;
    case 'h': printHelp();                 break;
    case 'r': {
      int32_t raw;
      if (hx711Read(raw)) { Serial.print("raw "); Serial.println(raw); }
      else                  Serial.println("! HX711 not responding");
      break;
    }
    case 'n': {
      uint32_t s = (uint32_t) arg.toInt();
      if (s == 0) { Serial.println("! usage: n <seconds>"); break; }
      windowSeconds = s;
      Serial.print("averaging window = "); Serial.print(s); Serial.println(" s");
      break;
    }
    case 'i': {
      uint32_t s = (uint32_t) arg.toInt();
      if (s == 0) { Serial.println("! usage: i <seconds>"); break; }
      itemWindowSeconds = s;
      Serial.print("per-item window = "); Serial.print(s); Serial.println(" s");
      break;
    }
    case 'd': {
      if (arg.length() == 0) { Serial.println("! usage: d <device-id>"); break; }
      deviceId = arg;
      Serial.println("device_id = " + deviceId);
      break;
    }
    default:
      Serial.println("? unknown command — h for help");
  }
}

// ---------------------------------------------------------------- lifecycle

void setup() {
  Serial.begin(115200);
  delay(200);

  pinMode(PIN_HX711_SCK, OUTPUT);
  pinMode(PIN_HX711_DT, INPUT);
  digitalWrite(PIN_HX711_SCK, LOW);   // LOW keeps the HX711 awake

  Serial.println();
  Serial.println("shelf_node_calibration — docs/iot/hardware.md §4");
  Serial.print("HX711 DT=GPIO"); Serial.print(PIN_HX711_DT);
  Serial.print(" SCK=GPIO");     Serial.println(PIN_HX711_SCK);

  if (hx711WaitReady(2000)) {
    int32_t raw;
    if (hx711Read(raw)) { Serial.print("HX711 responding, raw "); Serial.println(raw); }
  } else {
    Serial.println("! HX711 not responding — check DT/SCK and that VCC is 3V3.");
  }

  Serial.println();
  Serial.println("*** Let the node warm up for 30 MINUTES before taring. ***");
  Serial.println("The amplifier drifts until it is thermally settled, and a cold tare is");
  Serial.println("wrong by more than the divergences this rig exists to detect.");
  printHelp();
}

void loop() {
  String line;
  if (readLine(line)) handle(line);
}
