# E04 — Basculement avec état : ablation de pfsync

Statut : **dé-scopée / ignorée** (2026-12-17, décision du mainteneur ; pilotée par l'utilisateur). Aucun run exécuté et aucune preuve E04 revendiquée ; le rapport consigne le dé-scopage.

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
1. Restaurer le snapshot de la cellule ; état stable.
2. Depuis `client` : ouvrir un SSH vers l'hôte de `web` / linuxsrv et
   boucler une commande par seconde dans un journal horodaté ; démarrer
   `iperf3 -c <serveur> -t 60`.
3. En pleine session : `./harness/inject_fault.sh --apply poweroff-fw1`.
4. Noter si SSH/iperf survivent ; capturer la table d'états de FW2 pendant
   la reprise.

## Répétitions / critères de réussite
n=5 par cellule (10 runs). Réussite : cellule ON ≥4/5 de survie complète ;
cellule OFF ≥4/5 de rupture (le contraste est le résultat). Toute cellule
ambiguë est investiguée, pas moyennée.

## Artefacts
metadata.json (incl. nom du snapshot = le facteur), journaux SSH, JSON
iperf3, dumps de table d'états, journal de ping.
