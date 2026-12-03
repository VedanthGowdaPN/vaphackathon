# 5G NR Cell Radio & PRB SLA Specification

## Physical Resource Block (PRB) & Spectrum Parameters
- Band n78 (3.5 GHz mid-band TDD): 100 MHz channel bandwidth at 30 kHz subcarrier spacing yields 273 PRBs per slot.
- Downlink / Uplink PRB utilization SLA limits: utilization >= 80% is WARNING congestion; utilization >= 90% is CRITICAL overload.

## RF Link Quality & Packet Loss Thresholds
- Reference Signal Received Power (RSRP): healthy coverage >= -95 dBm; weak coverage warning < -100 dBm; critical cell-edge dropout < -110 dBm.
- Signal-to-Interference-plus-Noise Ratio (SINR): nominal >= 10 dB; degraded warning < 10 dB; critical interference < 5 dB.
- Block Error Rate (BLER) / packet loss SLA: must remain below 1.0% for URLLC/eMBB control traffic; >= 2.0% indicates severe interference or backhaul congestion.
