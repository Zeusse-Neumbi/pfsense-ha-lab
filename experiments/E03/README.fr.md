# E03 — Basculement non planifié (perte de courant)

Statut : **protocolisée, pas encore exécutée**.

## Question
Quelle est la durée d'interruption lorsque FW1 perd le courant sans
préavis, et le retour au démarrage se comporte-t-il comme le basculement
planifié (E02) ?

## Hypothèse
H1 : interruption ping médiane à la coupure ≤5 s (légèrement pire qu'en
planifié, E02) ; au redémarrage, FW1 reprend MASTER avec une interruption
≤3 s dès la reprise des battements.

## Variables
- Indépendante : `virsh destroy fw1` puis `virsh start fw1`.
- Contrôlées : snapshot `services-ready`, advbase 1 / skew 1, ping comme en E02.
- Dépendantes : nombre/durée des pings perdus dans les deux sens ; temps
  FW2→MASTER ; temps boot→MASTER de FW1 ; valeur de rétrogradation après
  retour (doit être 0).

## Procédure (résumé)
1. État stable ; démarrer le ping horodaté vers la VIP LAN et vers le
   cloud-tester.
2. `./harness/inject_fault.sh --apply poweroff-fw1` ; laisser le ping tourner.
3. Vérifier FW2 MASTER et la continuité ; `virsh start fw1`.
4. Vérifier FW1 de nouveau MASTER ; relever le sysctl de rétrogradation ;
   arrêter le ping après 20 s propres.

## Répétitions / critères de réussite
n=10. Réussite : H1 tient ; aucun run ne se termine en cerveau coupé en
deux (les deux MASTER) après le retour de FW1 ; aucune rétrogradation
bloquée. Comparer les distributions E02 vs E03 (planifié vs non planifié).

## Artefacts
metadata.json, journaux de ping (LAN + WAN), horodatages virsh, preuves
CARP/rétrogradation.
