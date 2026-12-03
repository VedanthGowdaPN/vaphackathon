# IRF540N Power MOSFET Electrical & Thermal Reference

## Absolute & Operating Ratings
- Device: IRF540N N-Channel HEXFET Power MOSFET (TO-220AB package).
- Maximum drain-source breakdown voltage (Vds): 100 V.
- Maximum gate-source voltage (Vgs): +/- 20 V; gate threshold Vgs(th) ranges from 2.0 V to 4.0 V.
- Continuous drain current (Id): 33 A at Tc = 25 C; derates to 23 A at Tc = 100 C.
- Maximum static drain-source on-resistance Rds(on): 0.044 ohm at Vgs = 10 V, Id = 16 A.
- Manufacturer maximum operating junction temperature (Tj_max): 175 C.
- Thermal resistance junction-to-case (R_theta_JC): 1.15 C/W; junction-to-ambient unheatsinked (R_theta_JA): 62 C/W.

## Project Field Protection & Derating Rules
- Clamp inductive switching transients on the drain below 85 V using a bidirectional or unidirectional TVS diode.
- Ohmic conduction power dissipation is P = Id^2 * Rds(on), and steady-state junction estimate is Tj = Ta + P * R_theta_JA.
- Project enclosure baseline R_theta_JA assumption is 8.5 C/W with a conservative project safety junction limit of 125 C (distinct from manufacturer Tj_max = 175 C).
- Field telemetry thresholds: Vds peak >= 85 V (WARNING), Vds peak >= 100 V (CRITICAL); enclosure temperature >= 80 C (WARNING), >= 100 C (CRITICAL).
