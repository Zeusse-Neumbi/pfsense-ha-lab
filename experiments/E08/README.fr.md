# E08 — Sensibilité temporelle CARP (advbase / advskew)

Statut : **en cours** (runs démarrés le 2026-12-17 ; snapshots dérivés `services-ready-timingA/B/C` vérifiés au démarrage). Extension optionnelle après
E02/E03.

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
