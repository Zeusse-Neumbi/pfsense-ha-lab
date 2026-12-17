# E02 — Basculement planifié (mode maintenance)

Statut : **vérifiée le 2026-12-17** (n=10, tout passe). Coupure ping de bascule/retour médiane 0,000 s ; prise en charge FW2 médiane 1,093 s (IQR 0,412, 0,421–1,601), reprise FW1 1,389 s (IQR 1,335, 0,532–2,034) ; aucune défaillance des sondes web/TCP VIP. Preuves : `results/raw/20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10`.

## Question
Quelle est la durée d'interruption lorsque FW1 se rétrograde volontairement
(mode maintenance), et lorsqu'il reprend ensuite MASTER ?

## Hypothèse
H1 : interruption médiane ≤3 s pour le basculement et ≤3 s pour le retour,
à un intervalle de ping de 0,2 s (pings horodatés client → VIP LAN).

## Variables
- Indépendante : type de panne = entrée/sortie du mode maintenance sur FW1.
- Contrôlées : snapshot `services-ready`, advbase 1 / skew 1, aucun trafic de fond.
- Dépendantes : nombre et durée des pings perdus (basculement, retour),
  temps des transitions FW2→MASTER / FW1→MASTER.

## Procédure (résumé)
1. État stable ; démarrer `ping -D -i 0.2 10.10.20.254` depuis le conteneur
   `client`.
2. `./harness/inject_fault.sh --apply planned-fw1` ; horodater l'action.
3. Vérifier FW2 MASTER ; quitter le mode maintenance ; vérifier FW1 MASTER.
4. Arrêter le ping ≥20 s après le retour ; exporter journal + états CARP.

## Répétitions / critères de réussite
n=10. Rapporter médiane/IQR/min/max par direction. Réussite : H1 tient et la
connectivité TCP vers le conteneur web est continue (les nouvelles
connexions réussissent pendant toute l'opération ; la survie de session est
la question d'E04, pas celle-ci).

## Artefacts
metadata.json, journal de ping horodaté, horodatages des transitions,
captures.
