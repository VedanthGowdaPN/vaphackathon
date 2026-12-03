# SX1276 LoRaWAN Transceiver & 4S LiFePO4 BMS Field Spec
- SX1276 sub-GHz LoRaWAN bands: IN865 (865–867 MHz), EU868 (868 MHz, 1.0% duty cycle), US915 (915 MHz).
- LoRaWAN spreading factors SF7 (~5.5 kbps) to SF12 (~250–290 bps); max TX power +20 dBm (+14 dBm typical); SX1276 link budget up to 168 dB with receiver sensitivity -148 dBm at SF12 / 125 kHz BW (-137 dBm nominal).
- 4S LiFePO4 (LFP) BMS pack: nominal 12.8 V (3.2 V/cell), full-charge cutoff 14.6 V (3.65 V/cell), over-discharge cutoff 10.0 V (2.50 V/cell).
- Li-Ion NMC BMS cell limits: 3.7 V nominal, 4.25 V overvoltage cutoff, 2.80 V undervoltage cutoff.
- BMS thermal interlock: disable battery charging below 0 C to prevent metallic lithium plating (charge 0–45 C, discharge -20 to 60 C).
