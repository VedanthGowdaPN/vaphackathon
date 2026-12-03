# ESP32-S3 Controller & 24 V Industrial Rail Reference

## ESP32-S3 Microcontroller Specifications
- Core: Dual-core Xtensa LX7 up to 240 MHz with 512 KB SRAM and Wi-Fi / Bluetooth LE 5.0.
- Supply operating voltage (VDD): 3.0 V to 3.6 V (nominal 3.3 V regulated rail).
- Programmable brownout detector (BOD) trip range: 2.44 V to 3.10 V; triggers safe reset on rail sag.
- Maximum GPIO source/sink current: 40 mA absolute per pin (recommended continuous <= 20 mA).
- 12-bit SAR ADC measurement span: 0 V to 3.1 V with 11 dB internal attenuation; do not exceed 3.6 V on any I/O pin.
- Industrial ambient operating temperature range: -40 C to +85 C (extended variant up to +105 C).

## 24 V Industrial Motor Bus Interface
- Nominal DC bus rail: 24.0 V industrial supply feeding half-bridge or H-bridge MOSFET stages.
- Project bus brownout thresholds: bus voltage < 20.0 V triggers WARNING brownout precursor; bus voltage < 18.0 V triggers CRITICAL undervoltage fault.
- Gate-driver and logic step-down stage regulates 24 V bus down to 12 V (gate drive) and 3.3 V (ESP32-S3 logic).
