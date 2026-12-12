# Subject 8 — pfSense high availability (CARP / pfsync / VIP)

<!-- Final report skeleton (EN). French twin: main.fr.md. Figures are shared;
     captions/axis labels are translated per version. Fill from run artifacts
     in results/raw/<run-id>/ — never from memory. -->

## Abstract
_TODO after E01–E08._

## 1. Introduction and research questions
From `docs/en/01-research-protocol.md`.

## 2. Background
CARP/VHID, pfsync, XMLRPC sync, VIP types, Kea DHCP HA; VirtualBox vs KVM
bridges; macvlan containers; reproducibility in experimental networking.

## 3. Methodology
Steady-state definition, snapshot discipline, fault injection, metrics,
repetitions, statistics (median/IQR/min/max), threats to validity.

## 4. Architecture and implementation
Address plan (`docs/en/02-address-plan.md`), equivalence matrix
(`docs/en/04-equivalence-matrix.md`), build gates G0–G7.

## 5. Results
One subsection per experiment E01–E08: hypothesis, distribution table,
annotated time-series figure, verdict.

## 6. Discussion
Planned vs unplanned failover; what pfsync actually buys (E04); failure
location asymmetries (E05); timing knob economics (E08).

## 7. Limitations and validity
Virtualisation jitter, double NAT, no physical plant, small n.

## 8. Conclusion

## Appendices
A. Runbook excerpts · B. Version inventory · C. Artifact hashes (SHA-256) ·
D. Glossary (EN/FR)
