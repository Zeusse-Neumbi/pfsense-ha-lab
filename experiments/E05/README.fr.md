# E05 — Localisation de panne : perte LAN vs WAN vs SYNC

Statut : **protocolisée, pas encore exécutée**.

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
