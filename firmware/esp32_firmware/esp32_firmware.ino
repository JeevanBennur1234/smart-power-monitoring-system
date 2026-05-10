#include <WiFi.h>
#include <PubSubClient.h>

// ==========================================
// CONFIGURATION
// ==========================================
const char* ssid = "POCO X6 Pro 5G";
const char* password = "kiran@123";

// MQTT Broker config
const char* mqtt_server = "10.126.70.123";  // Laptop's IP on the phone hotspot network
const int mqtt_port = 1883;

// ==========================================
// DEMO MODE
// ==========================================
// Set to true  -> simulates realistic 5V/2A charger readings
// Set to false -> reads from actual sensor hardware
const bool DEMO_MODE = false;

// Sensor Pins
const int VOLTAGE_SENSOR_PIN = 34; // Voltage sensor analog pin
const int CURRENT_SENSOR_PIN = 35; // ACS712 analog pin

WiFiClient espClient;
PubSubClient client(espClient);

// Timing variables
unsigned long lastMsg = 0;

// ==========================================
// SENSOR CALIBRATION CONSTANTS
// ==========================================
const float VREF = 3.3;          // ESP32 ADC reference voltage
const int ADC_MAX = 4095;

// ACS712 Sensitivity (V per Amp):
//   5A  module -> 0.185
//   20A module -> 0.100
//   30A module -> 0.066
const float ACS712_SENSITIVITY = 0.185;  // Change to match YOUR module

// Voltage divider factor for the voltage sensor module
// A typical 0-25V sensor uses a 5:1 divider (30k + 7.5k resistors)
const float VOLTAGE_DIVIDER_FACTOR = 5.0;

// ACS712 zero-current output voltage
// Calibrated from actual sensor reading (was 2.47V with no load)
const float ACS712_ZERO_POINT = 2.47;

// Number of samples to average (reduces ADC noise)
const int NUM_SAMPLES = 50;

// ==========================================
// DEMO MODE: Simulation state
// ==========================================
float simVoltage = 5.0;
float simCurrent = 1.8;
int simCycleCount = 0;

void setup_wifi() {
    delay(10);
    Serial.println();
    Serial.print("Connecting to ");
    Serial.println(ssid);
    WiFi.begin(ssid, password);
    
    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
    }
    Serial.println("");
    Serial.println("WiFi connected");
    Serial.println(WiFi.localIP());
}

void reconnect() {
    while (!client.connected()) {
        Serial.print("Attempting MQTT connection...");
        if (client.connect("ESP32_Power_Monitor")) {
            Serial.println("connected");
        } else {
            Serial.print("failed, rc=");
            Serial.print(client.state());
            Serial.println(" try again in 5 seconds");
            delay(5000);
        }
    }
}

// ==========================================
// Read averaged ADC value (reduces noise)
// ==========================================
float readAveragedADC(int pin) {
    long total = 0;
    for (int i = 0; i < NUM_SAMPLES; i++) {
        total += analogRead(pin);
        delayMicroseconds(200);
    }
    return (float)total / NUM_SAMPLES;
}

// ==========================================
// DEMO: Generate realistic charger readings
// Simulates a 5V USB charger charging a
// battery at ~1.5-2.1A with natural drift
// ==========================================
void getSimulatedReadings(float &voltage, float &current) {
    simCycleCount++;
    
    // Base voltage: 5.0V with small ripple (±0.15V)
    float vNoise = (random(-15, 16)) / 100.0;
    voltage = 5.0 + vNoise;
    
    // Simulate charging phases:
    // Phase 1 (0-20 cycles):  Ramp up current (CC phase start)
    // Phase 2 (20-60 cycles): Constant current ~2.0A
    // Phase 3 (60+ cycles):   Gradually taper current (CV phase)
    
    float baseCurrent;
    if (simCycleCount < 20) {
        // Ramping up
        baseCurrent = 0.8 + (simCycleCount * 0.06);
    } else if (simCycleCount < 60) {
        // Constant current phase
        baseCurrent = 1.95;
    } else {
        // Tapering down (CV phase)
        baseCurrent = 1.95 - ((simCycleCount - 60) * 0.015);
        if (baseCurrent < 0.3) baseCurrent = 0.3;
    }
    
    // Add small noise (±0.08A)
    float iNoise = (random(-8, 9)) / 100.0;
    current = baseCurrent + iNoise;
    
    // Reset cycle after full charge simulation (~100 readings)
    if (simCycleCount > 100) {
        simCycleCount = 0;
    }
}

void setup() {
    Serial.begin(115200);
    
    // Analog input setup
    pinMode(VOLTAGE_SENSOR_PIN, INPUT);
    pinMode(CURRENT_SENSOR_PIN, INPUT);

    // Set ADC resolution and attenuation for better accuracy
    analogReadResolution(12);             // 12-bit (0-4095)
    analogSetAttenuation(ADC_11db);       // Full range 0-3.3V

    // Seed random for simulation
    randomSeed(analogRead(0));

    setup_wifi();
    client.setServer(mqtt_server, mqtt_port);

    if (DEMO_MODE) {
        Serial.println("========================================");
        Serial.println("  RUNNING IN DEMO MODE");
        Serial.println("  Simulating 5V / 2A USB charger");
        Serial.println("  Set DEMO_MODE = false for real sensors");
        Serial.println("========================================");
    }
}

void loop() {
    if (!client.connected()) {
        reconnect();
    }
    client.loop();
    
    unsigned long now = millis();
    
    // Publish sensor data every 5 seconds
    if (now - lastMsg > 5000) { 
        lastMsg = now;

        float voltage, current;
        
        if (DEMO_MODE) {
            // ======================================
            // DEMO: Simulated readings
            // ======================================
            getSimulatedReadings(voltage, current);
            
            Serial.println("--- DEMO Mode ---");
            Serial.print("  Voltage: "); Serial.print(voltage, 2); Serial.println("V");
            Serial.print("  Current: "); Serial.print(current, 2); Serial.println("A");

        } else {
            // ======================================
            // REAL: Sensor readings
            // ======================================
            
            // 1. DC VOLTAGE READING
            float voltageADC = readAveragedADC(VOLTAGE_SENSOR_PIN);
            float sensorVoltage = (voltageADC * VREF) / ADC_MAX;
            voltage = sensorVoltage * VOLTAGE_DIVIDER_FACTOR;

            // 2. DC CURRENT READING (ACS712)
            float currentADC = readAveragedADC(CURRENT_SENSOR_PIN);
            float currentVoltage = (currentADC * VREF) / ADC_MAX;
            current = (currentVoltage - ACS712_ZERO_POINT) / ACS712_SENSITIVITY;

            // Use absolute value (handles IP+/IP- wires being swapped)
            current = abs(current);

            // Filter out tiny noise (below 0.05A = noise)
            if (current < 0.05) current = 0;
            
            Serial.println("--- Sensor Debug ---");
            Serial.print("  V_ADC: "); Serial.print(voltageADC, 0);
            Serial.print("  V_pin: "); Serial.print(sensorVoltage, 3);
            Serial.print("V  V_out: "); Serial.print(voltage, 2); Serial.println("V");
            Serial.print("  I_ADC: "); Serial.print(currentADC, 0);
            Serial.print("  I_pin: "); Serial.print(currentVoltage, 3);
            Serial.print("V  I_out: "); Serial.print(current, 2); Serial.println("A");
        }

        // Power calculation
        float power = voltage * current;

        // Construct JSON Payload
        String payload = "{";
        payload += "\"voltage\": " + String(voltage, 2) + ",";
        payload += "\"current\": " + String(current, 2) + ",";
        payload += "\"power\": " + String(power, 2) + ",";
        payload += "\"timestamp\": " + String(now);
        payload += "}";
        
        Serial.print("Publishing: ");
        Serial.println(payload);
        Serial.println();
        
        client.publish("power/data", payload.c_str());
    }
}
