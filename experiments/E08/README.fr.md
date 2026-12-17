# E08 — Sensibilité temporelle CARP (advbase / advskew)

Statut : **vérifiée le 2026-12-17** (25/25 runs valides, `passed=True` ; A n=10, B n=10, C n=5) depuis `services-ready-timingA/B/C` vérifiés au démarrage (porte d'état stable PASS, pfsync syncok 1). Preuves : A `results/raw/20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10`, B `results/raw/20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10`, C `results/raw/20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05`. Interruption de basculement médiane A 2,817 s / B 5,207 s / C 3,336 s (prise en charge 3,103 / 5,541 / 3,400 s) ; battements au repos 0,967 / 0,500 / 0,717 CARP/s (58 / 30 / 43 paquets par 60 s, vhid1), 0 flap de rôle. H8 : échelle A→B soutenue (interruption ×1,85, battements ×0,517) ; C ralentit l'espacement d'annonce à 1,399 s mais ne change la prise en charge que de ~+0,30 s et l'interruption que de ~+0,52 s vs A, donc « pas matériellement » ne tient que dans cette marge.

## Question
Comment les paramètres d'annonce CARP arbitrent-ils entre vitesse de
détection et stabilité ? Que coûte advbase=2 en durée d'interruption par
rapport au défaut advbase=1 ?

## Hypothèse
H8 : l'interruption de basculement suit advbase (médiane ≈ advbase +
fenêtre de skew). advbase=2 double à peu près le délai de détection vs
advbase=1, tandis que le trafic (battements/s observés sur le pont) est
divisé par deux. Le skew 1 vs 100 sur le primaire ne modifie guère le
délai de reprise de FW2 (il gouverne la préférence de préemption, pas la
détection par le backup).

## Variables
- Indépendante : profil A (base 1, skew 1/101) vs profil B (base 2, skew
  1/101) ; profil C ponctuel (base 1, skew 100 sur FW1) pour tester
  l'allégation sur le skew.
- Contrôlées : lignée de snapshots par profil (`services-ready-timingA/B/C`),
  panne = arrêt électrique FW1 comme en E03, ping @0,2 s.
- Dépendantes : distribution d'interruption (basculement), taux de
  battement mesuré par `tcpdump proto 112` sur `br-lan`, tout événement de
  flap en 5 min d'inactivité.

## Procédure (résumé)
1. Restaurer le snapshot du profil ; état stable ; 60 s de capture au
   repos (contrôle de flap + taux de battement de base).
2. Boucle de ping ; `virsh destroy fw1` ; mesurer l'interruption ;
   `virsh start fw1`.
3. Répéter ; restaurer le profil suivant ; procédure identique.

## Répétitions / critères de réussite
n=10 par profil A/B, n=5 pour C. Réussite : ordre A < B en interruption
médiane et rate_B ≈ rate_A / 2. Rapporter les distributions complètes ;
cette expérience quantifie le réglage, elle ne le « règle pas pour
réussir ».

## Artefacts
metadata.json (profil dans le champ `carp_profile`), journaux de ping,
résumés pcap du taux de battement, journaux de flap au repos.
