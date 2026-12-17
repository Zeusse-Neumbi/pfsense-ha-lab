# E06 — Basculement DHCP/Kea

Statut : **protocolisée, pas encore exécutée**.

## Question
Les clients LAN peuvent-ils obtenir/renouveler des baux depuis FW2 pendant
que FW1 est éteint, avec la HA Kea hot-standby sur le lien SYNC — et
qu'annonce le DHCP ?

## Hypothèse
H6 : avec la HA Kea activée et la portée LAN annonçant passerelle/DNS =
`10.10.20.254` (la VIP), un client qui libère/renouvelle pendant que FW1
est éteint obtient quand même un bail valide de FW2 (après la fenêtre de
détection partner-down), et `Status > DHCP Leases` des deux nœuds montre
les deux pairs en ligne avant la panne.

## Variables
- Indépendante : FW1 démarré vs éteint (`virsh destroy`) au moment du
  renouvellement.
- Contrôlées : snapshot `services-ready` (HA Kea configurée), bail de test court.
- Dépendantes : réussite/délai d'obtention du bail, valeurs passerelle/DNS
  offertes, transitions d'état partenaire Kea HA, visibilité du bail sur FW2.

## Procédure (résumé)
1. État stable ; relever le statut Kea HA (capture/texte) des deux nœuds.
2. Dans le conteneur `client` : release+renew `dhclient` avec FW1 démarré
   (contrôle).
3. Répéter le renouvellement avec FW1 détruit ; le chronométrer ; capturer
   les options offertes.
4. Redémarrer FW1 ; vérifier la convergence des bases de baux (même bail
   des deux côtés).

## Répétitions / critères de réussite
n=5 par cellule. Réussite : le renouvellement réussit dans les deux
cellules ; la passerelle/DNS offertes sont la VIP dans les deux cas ;
aucun bail n'est offert deux fois. Mode d'échec à documenter s'il survient :
délai partner-down (secondes) — rapporter sa distribution, ne pas le
régler pendant l'expérience.

## Artefacts
metadata.json, journaux dhclient horodatés, captures du statut Kea HA,
exports des tables de baux des deux nœuds.
