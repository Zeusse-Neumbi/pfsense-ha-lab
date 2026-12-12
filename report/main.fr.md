# Sujet 8 — Haute disponibilité pfSense (CARP / pfsync / VIP)

<!-- Squelette du rapport final (FR). Jumeau anglais : main.en.md. Les figures
     sont partagées ; les légendes/axes sont traduits par version. Remplir
     depuis les artefacts des runs dans results/raw/<run-id>/ — jamais de
     mémoire. -->

## Résumé
_À compléter après E01–E08._

## 1. Introduction et questions de recherche
Depuis `docs/fr/01-research-protocol.md`.

## 2. Contexte
CARP/VHID, pfsync, synchronisation XMLRPC, types de VIP, HA DHCP Kea ;
VirtualBox vs ponts KVM ; conteneurs macvlan ; reproductibilité en
expérimentation réseau.

## 3. Méthodologie
Définition de l'état stable, discipline de snapshots, injection de pannes,
métriques, répétitions, statistiques (médiane/IQR/min/max), menaces pour
la validité.

## 4. Architecture et implémentation
Plan d'adressage (`docs/fr/02-address-plan.md`), matrice d'équivalence
(`docs/fr/04-equivalence-matrix.md`), portes de construction G0–G7.

## 5. Résultats
Une sous-section par expérience E01–E08 : hypothèse, tableau de
distribution, figure de série temporelle annotée, verdict.

## 6. Discussion
Basculement planifié vs non planifié ; ce que pfsync apporte réellement
(E04) ; asymétries selon la localisation de panne (E05) ; économie du
réglage temporel (E08).

## 7. Limites et validité
Gigue de virtualisation, double NAT, absence d'installation physique,
petit n.

## 8. Conclusion

## Annexes
A. Extraits de procédures · B. Inventaire des versions · C. Hashes des
artefacts (SHA-256) · D. Glossaire (FR/EN)
