# E06 — Basculement DHCP/Kea

Statut : **vérifiée le 2026-12-17** (10 runs, tout passe : 5 témoins + 5 en panne). Témoin : offre 10.10.20.150, passerelle/DNS VIP 10.10.20.254, server-id 10.10.20.252, délai jusqu'au bail médian 0,575 s (0,571–1,177), bail actif sur les deux nœuds avec la même expiration, aucun doublon d'adresse/MAC actif. Panne (FW1 détruit ; sondes à essai unique répétées jusqu'à ce que FW2 serve un bail) : délai depuis l'extinction médian 62,253 s (IQR 1,231, 61,058–63,092 ; cohérent avec le max-response-delay 60 s de Kea), 21–24 essais, server-id 10.10.20.253, offre .150 avec passerelle/DNS VIP, bail visible sur FW2 pendant la panne et convergé vers les deux nœuds après redémarrage de FW1, pairs Kea HA en ligne avant/après. Preuves : témoin `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`, panne `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`.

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
