# IRF540N Power MOSFET Datasheet & Protection Spec
- Device: IRF540N N-Channel Power MOSFET (TO-220AB); Vds max = 100 V, Vgs max = +/- 20 V, Vgs(th) = 2.0 to 4.0 V.
- Continuous Id = 33 A at 25 C (23 A at 100 C); Rds(on) max = 44 mOhm (0.044 ohm) at Vgs = 10 V, Id = 16 A; gate charge Qg max = 71 nC.
- Operating Tj = -55 C to +175 C (manufacturer Tj_max = 175 C); R_theta_JC = 1.15 C/W, unheatsinked R_theta_JA = 62 C/W.
- IRF540N field protection: exceeding Vds = 100 V or Tj = 175 C risks avalanche breakdown; clamp inductive switching transients below 85 V via flyback diode or TVS clamp (Vds >= 85 V WARNING, >= 100 V CRITICAL).
- MOSFET loss P = Id^2 * Rds(on), Tj = Ta + P * R_theta_JA; project enclosure baseline R_theta_JA = 8.5 C/W, project safety limit Tj = 125 C, enclosure temp >= 80 C WARNING, >= 100 C CRITICAL.
