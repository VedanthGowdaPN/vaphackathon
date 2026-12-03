# TVS Clamp & Thermal Derating Project Maintenance Spec

- TVS transient suppression warning: inductive Vds ringing >= 85 V requires snubber or TVS inspection; Vds >= 100 V triggers CRITICAL shutdown.
- Supply rail maintenance thresholds: bus voltage < 20.0 V is a WARNING brownout precursor; bus voltage < 18.0 V is CRITICAL.
- Enclosure thermal maintenance thresholds: node temperature >= 80 C triggers WARNING derating; temperature >= 100 C triggers CRITICAL thermal runaway response.
- MOSFET ohmic power dissipation follows P = Id^2 * Rds(on) and steady-state junction estimate follows Tj = Ta + P * R_theta_JA.
- Project baseline thermal resistance assumption: R_theta_JA defaults to 8.5 C/W as a configurable project-level assumption for the simulated enclosure and cooling arrangement (not the IRF540N manufacturer's universal thermal resistance).
- Conservative project safety threshold for estimated MOSFET junction temperature Tj is 125 C (project-level engineering guardrail, distinct from manufacturer absolute maximum ratings).
- Sealed IP65 motor nodes without forced airflow must derate continuous drain current when ambient Ta exceeds 55 C or heatsink R_theta_JA exceeds 12 C/W.
