# E01 — État de base et synchronisation de configuration

Statut : **vérifiée le 2026-12-17** (n=5, tout passe). Latence médiane de création d'alias 1,609 s (IQR 0,010, 1,592–1,740), suppression 1,509 s (IQR 0,113, 1,439–1,611) ; CARP inchangé et Host IDs pfsync 1+2 pendant toute la campagne. Preuves : `results/raw/20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05` (statistiques issues de `tools/analyze_results.py`).

## Question
Le cluster atteint-il et maintient-il un état stable vérifiable, et en
combien de temps un changement de configuration fait sur FW1 apparaît-il
sur FW2 ?

## Hypothèse
H0-base : FW1 MASTER / FW2 BACKUP sur les deux VIP ; les deux Filter Host
IDs visibles sur les deux nœuds ; un alias créé sur FW1 apparaît sur FW2
en ≤10 s.

## Variables
- Indépendante : création + suppression d'un alias de test (`LAB_E01`) sur
  FW1 uniquement.
- Contrôlées : snapshot `services-ready`, aucune panne, état stable vérifié.
- Dépendantes : latence de synchronisation (s), états CARP, ensembles de
  Host IDs pfsync, statut Kea HA.

## Procédure (résumé)
1. Restaurer `services-ready` ; vérifier l'état stable
   (`harness/check_steady_state.sh`).
2. Créer l'alias `LAB_E01` sur FW1 ; interroger FW2 toutes les 0,5 s
   jusqu'à son apparition.
3. Le supprimer sur FW1 ; interroger jusqu'à sa disparition sur FW2.
4. Capturer les preuves `Status > CARP` des deux nœuds.

## Répétitions / critères de réussite
n=5. Réussite : l'alias apparaît/disparaît sur FW2 en ≤10 s à chaque fois ;
aucun INIT ni double-MASTER observé. Les échecs sont consignés comme
résultats, pas masqués.

## Artefacts
`results/raw/<run-id>/` : metadata.json, journal de sondage de l'alias,
captures/texte `Status > CARP`.
