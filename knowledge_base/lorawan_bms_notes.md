# LoRaWAN Telemetry & Battery Management System (BMS) Notes

## LoRaWAN Sub-GHz Link Budget & Duty Cycle
- Regional ISM bands: IN865 (865–867 MHz), EU868 (863–870 MHz), US915 (902–928 MHz).
- Spreading factors SF7 through SF12 trade data rate (~5.5 kbps at SF7/125 kHz down to ~250 bps at SF12/125 kHz) for receiver sensitivity down to -137 dBm.
- Maximum link budget exceeds 145 dB at +14 dBm TX power; EU868 sub-band duty cycle is capped at 1.0%.

## Battery Management System (BMS) Protection Thresholds
- Li-Ion NMC/LCO cell limits: overvoltage charge cutoff 4.25 V/cell (nominal 3.7 V), undervoltage discharge cutoff 2.80 V/cell.
- LiFePO4 (LFP) cell limits: nominal 3.2 V/cell, max charge cutoff 3.65 V/cell, min discharge cutoff 2.50 V/cell.
- Pack thermal envelope: charging permitted between 0 C and 45 C; discharging permitted between -20 C and 60 C.
