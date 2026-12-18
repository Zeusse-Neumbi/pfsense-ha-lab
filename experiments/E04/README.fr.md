# E04 — Basculement avec état : ablation de pfsync

Statut : **vérifiée le 2026-12-18**. E04 avait été dé-scopée le 2026-12-17 et a
été rétablie à la demande de l'utilisateur le 2026-12-18 ; n=5 par cellule
(10 runs), tous les runs `outcome_matches=true`. **H2 soutenue :** avec pfsync
activé, les sessions ont survécu 5/5 ; avec pfsync désactivé, elles ont cassé
5/5.

## Question
pfsync préserve-t-il réellement les sessions établies lors du basculement —
et CARP seul (pfsync désactivé) échoue-t-il à le faire ?

## Hypothèse
H2 : avec pfsync activé, une session SSH et un flux TCP iperf3 de 60 s
traversant FW1 survivent à `virsh destroy fw1` (FW2 prend le relais, les
flux continuent). Avec pfsync désactivé (snapshot
`services-ready-pfsync-off`), les deux sessions cassent et doivent être
rétablies, bien que la VIP bascule toujours.

## Variables
- Indépendante (factoriel) : pfsync activé vs désactivé × panne = arrêt
  électrique de FW1.
- Contrôlées : même lignée de snapshots, mêmes scripts de trafic, mêmes
  temporisations.
- Dépendantes : survie de la session SSH (commandes répondues chaque
  seconde ?), achèvement iperf3 + retransmissions, présence dans la table
  d'états de FW2 (compte `pfctl -ss` / flux précis).

## Procédure (résumé, par cellule)
1. Restaurer le snapshot de la cellule ; état stable. La cellule OFF restaure
   `services-ready-pfsync-off` et lance la porte avec
   `STEADY_STATE_PFSYNC=off` (vérifie que la configuration pfsync est
   désactivée et que `pfsync0` n'a pas de `syncdev` ; contrôles CARP, Kea et
   VIP inchangés).
2. Depuis `lab-client` (10.10.20.100, sessions routées via les VIP/NAT du
   pare-feu) : ouvrir un SSH vers le serveur E04 (`lab-e04-server`,
   10.10.10.102) et boucler une commande par seconde pendant 60 ticks dans un
   journal horodaté ; démarrer `iperf3 -c 10.10.10.102 -t 60 -b 20M -J`
   (plafond 20 Mbit/s pour éviter de saturer la NIC virtuelle ; le serveur est
   redémarré à chaque run).
3. En pleine session : `./harness/inject_fault.sh --apply poweroff-fw1` ; FW1
   reste éteint pendant le reste de la session.
4. Noter si SSH/iperf survivent ; capturer la table d'états de FW2 pendant
   la reprise.

Le serveur E04 optionnel est géré par
`harness/e04-server.sh start|stop|status` : `lab-e04-server` sur lab-cloud à
10.10.10.102, sshd à clé uniquement + iperf3, clé publique de l'hôte montée en
lecture seule (aucun secret dans l'image ni dans le dépôt). Chaque run
restaure son snapshot et passe sa porte avant le trafic.

## Répétitions / critères de réussite
n=5 par cellule (10 runs). Réussite : cellule ON ≥4/5 de survie complète ;
cellule OFF ≥4/5 de rupture (le contraste est le résultat). Toute cellule
ambiguë est investiguée, pas moyennée.

## Résultats (2026-12-18)
Cellule ON (snapshot `services-ready`, le snapshot = le facteur ; 5 runs
`20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`) : SSH survit 5/5
(60/60 ticks ; intervalle max entre ticks 4,327–4,390 s, médiane 4,385,
IQR 0,035), iperf3 terminé 5/5 (150 077 440 octets chaque fois ;
retransmissions 97–141, médiane 116), états correspondants sur FW2 10 avant /
10 après bascule, coupure VIP LAN médiane 2,712 s (IQR 0,001, 2,712–3,336),
prise en charge FW2 médiane 2,984 s (2,715–3,384).

Cellule OFF (snapshot `services-ready-pfsync-off` ; 5 runs, chronologiques
`20261218T004335Z-e04-r03`, `20261218T004648Z-e04-r04`,
`20261218T005002Z-e04-r05`, `20261218T005659Z-e04-r01`,
`20261218T010013Z-e04-r02`) : SSH casse 5/5 (sortie 255 après 5–6 ticks),
iperf3 casse 5/5 (timeout tué à 95 s, code -9, aucun achèvement ni octet),
états correspondants sur FW2 0 avant / 0 après bascule (base FW1 10),
coupure VIP LAN médiane 2,921 s (IQR 0,414, 2,526–3,336), prise en charge
FW2 médiane 3,066 s (2,826–3,595). La VIP bascule dans les deux cellules, donc
le contraste isole la synchronisation d'état.

Snapshots : ON `services-ready` (base pfsync activé). OFF
`services-ready-pfsync-off`, dérivé de `services-ready` le 2026-12-18 via
`e04-pfsync-off.yml` (porte vérifiée au démarrage 17/17 PASS ; réexécution du
playbook idempotente `changed=0`), SHA-256 de configuration fw1
`7654247673c74e722df96f7c99b02349d067a370cba9feef46acba65a5c27784`, fw2
`72796ff1af61f2bdf21cbbbf1a87e8ffa992eedf8322a3e64e54acb922221f34`,
sauvegarde de configuration `20261218T002230Z` (hashes seuls, jamais le
contenu). PR de préparation/preuve : #164 (variante de porte,
`e04-pfsync-off.yml`, serveur E04), #165 (correctif d'assertion du playbook),
#166 (analyseur), #167 (preuves ON), #168 (preuves OFF).

## Artefacts
metadata.json (dont le nom du snapshot = le facteur et cell=pfsync-on/off),
journaux SSH, JSON iperf3, dumps de table d'états, journal de ping, résumé de
run.
