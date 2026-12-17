# E05 — Localisation de panne : perte LAN vs WAN vs SYNC

Statut : **exécutée le 2026-12-17** (15 runs, 5 par cellule ; la cellule est dans le champ `fault` des métadonnées). LAN-down : FW2 MASTER sur les deux VIP 5/5, rétrogradation FW1 +240 5/5, coupure VIP LAN médiane 3,127 s (IQR 0,623, 2,711–3,336), ping WAN continu ; anomalies : instantané final des rôles valide seulement 2/5 (FW1 transitoirement vhid1 BACKUP/vhid2 MASTER après restauration) et `syncok` pfsync de FW1 tombé à 0 en r04 (>60 s jusqu'au prochain rétablissement du snapshot). WAN-down : **H4 non soutenue** — FW2 n'est devenu MASTER que pour WAN vhid2 tandis que FW1 gardait LAN vhid1 MASTER (rétrogradation 0) ; coupure WAN 2,712 s (IQR 0,417, 2,503–3,128), LAN continu ; les 5 runs à hypothesis_pattern=false/passed=false sont des mesures valides qui réfutent H4, pas des défaillances du harnais. SYNC-down : aucun déplacement de VIP, aucune perte de ping, un alias créé sur FW1 reste absent de FW2 pendant la coupure SYNC, `syncok` pfsync et la réplication sont rétablis après remontée du lien, et l'alias manqué se propage à la prochaine sauvegarde FW1 ; motif conforme 5/5. Preuves : LAN-down `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`, WAN-down `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`, SYNC-down `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05`.

## Question
Quand un seul lien de FW1 tombe, qu'est-ce qui bouge, qu'est-ce qui se
rétrograde, et qu'est-ce qui devient silencieusement obsolète ? (C'est
l'expérience cerveau coupé en deux / secondaire obsolète.)

## Hypothèse
H4 : LAN-down ou WAN-down sur FW1 rétrograde FW1 (rétrogradation +240) de
sorte que **toutes** ses VIP passent à FW2. SYNC-down ne déplace rien : les
VIP restent en place, mais pfsync et XMLRPC s'arrêtent — FW2 devient un
secondaire obsolète tout en affichant BACKUP.

## Variables
- Indépendante : quel tap FW1 tombe (`fw1-lan-down` / `fw1-wan-down` /
  `fw1-sync-down` via `ip link set`), puis remonte.
- Contrôlées : snapshot `services-ready`, ADVBASE 1, ping des deux VIP en continu.
- Dépendantes : résultat MASTER/BACKUP par VIP, sysctl de rétrogradation,
  continuité ping par segment, comportement de synchronisation de
  configuration après retour de SYNC (un changement manqué se resynchronise-
  t-il automatiquement à la prochaine sauvegarde FW1 ?).

> Remarque : le harnais implémenté utilise libvirt `virsh domif-setlink`
> au lieu de `ip link set` (voir `docs/fr/runbooks/harness.md`).

## Procédure (résumé, par cellule)
1. État stable ; pings vers VIP LAN + VIP WAN en cours.
2. Injecter le lien-down de la cellule pendant 30 s ; relever les états
   toutes les 5 s.
3. Lien up ; relever la reprise (états, rétrogradation revenue à 0, reprise
   de synchronisation).
4. Pendant la cellule SYNC-down : faire un changement d'alias de test sur
   FW1, observer FW2.

## Répétitions / critères de réussite
n=5 par cellule. Réussite : motif H4 observé (LAN/WAN = rétrogradation
totale ; SYNC = aucun déplacement de VIP + réplication figée). Tout
double-MASTER est un résultat majeur avec preuve pcap
(`tcpdump proto 112` sur `br-lan`/`br-cloud`).

## Artefacts
metadata.json (cellule dans le champ `fault`), chronologies d'états,
valeurs de rétrogradation, pcap des runs anormaux, observations de
synchronisation d'alias.
