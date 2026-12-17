# E07 — Continuité de service via la VIP WAN (port-forward)

Statut : **vérifiée le 2026-12-17** (5 runs principaux + contrôle négatif r07, tout passe ; r07 remplace r06). Runs principaux (règle liée à la VIP CARP WAN 10.10.10.254:8080) : page marqueur vérifiée, FW2 MASTER ~3 s, coupure 3,078–3,227 s (médiane 3,155 s), 21 requêtes réussies pendant l'arrêt de FW1, queue propre 20 s après retour. Contrôle négatif r07 (relié à chaud à l'IP WAN physique de FW1 10.10.10.11 depuis `services-ready-e07`) : URL physique 4 succès de base à intervalle 1,0 s, 21 échantillons hors fenêtre tous en échec, queue propre, URL VIP base 0, rôles finaux valides ; remplace r06 `20261217T173216Z-e07-r06` (0 succès, 5 échecs). Preuves : principal `results/raw/20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`, négatif r07 `results/raw/20261217T182812Z-e07-r07` (r06 conservé inchangé).

## Question
Un service entrant publié sur la VIP CARP WAN (port-forward vers le
conteneur web) reste-t-il joignable depuis le côté cloud pendant le
basculement ?

## Hypothèse
H7 : avec la destination du port-forward liée à la VIP WAN (pas à une IP
WAN physique), `http://10.10.10.254:8080/` depuis `cloud-tester` survit à
l'arrêt de FW1 après la transition CARP, parce que la VIP et l'état du NAT
suivent le nouveau MASTER.

## Variables
- Indépendante : FW1 démarré vs arrêt électrique (panne comme en E03), FW1
  maintenu éteint pendant la bascule + 20 s de la Procédure (plus 20 s propre
  après retour).
- Contrôlées : snapshot `services-ready` + règle de port-forward E07 ajoutée
  et snapshotée en `services-ready-e07` avant les runs ; le contrôle négatif
  part de `services-ready-e07` et relie la règle à l'IP WAN physique de FW1
  avant la panne.
- Dépendantes : taux de succès HTTP @1 req/s depuis cloud-tester, fenêtre
  d'interruption, identité de la réponse (page marqueur du web-root)
  prouvant le même backend.

## Procédure (résumé)
1. État stable ; boucler `curl` chaque seconde depuis `cloud-tester` vers
   l'URL VIP dans un journal horodaté ; vérifier la page marqueur avant la
   panne.
2. `virsh destroy fw1` en pleine boucle ; continuer le curl pendant le
   basculement + 20 s.
3. `virsh start fw1` ; continuer jusqu'à 20 s propres après le retour.
4. Contrôle négatif (clairement étiqueté ; r07 remplace r06) : même test
   avec le forward lié à l'IP WAN physique de FW1 — rupture attendue
   (contraste pour H3/H7).

## Répétitions / critères de réussite
n=5 (+ contrôle négatif ; r07 remplace r06). Réussite : la cellule principale
ne perd que la transition CARP ; le contrôle négatif casse comme prévu.

## Artefacts
metadata.json, journal curl horodaté, export de la règle NAT, chronologie
des états CARP.
