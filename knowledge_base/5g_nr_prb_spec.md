# 5G NR gNodeB FR1 Physical Resource Block (PRB) & SLA Spec
- 5G NR FR1 spans 410 MHz to 7125 MHz; Band n78 (3300–3800 MHz, 3.5 GHz TDD) at 30 kHz SCS and 100 MHz bandwidth yields 273 PRBs per slot (12 subcarriers per PRB = 3276 active subcarriers).
- 5G NR PRB utilization: >= 80% WARNING congestion; > 85% for 3 consecutive windows triggers Congestion Load Balance alert; >= 90% CRITICAL overload.
- 5G NR RF thresholds: RSRP >= -95 dBm healthy, < -100 dBm warning, < -110 dBm critical (< -112 dBm handover risk); SINR >= 10 dB nominal, < 10 dB warning, < 5 dB critical (< 3.0 dB severe).
- 5G NR BLER / packet loss SLA < 1.0%; > 10% triggers MCS (Modulation Coding Scheme) step-down. Root causes: sector tilt mismatch, L-band/C-band uplink interference, backhaul SCTP jitter.
