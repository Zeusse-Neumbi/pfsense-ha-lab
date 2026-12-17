# 01 — Protocole de recherche

## Question de recherche

Un cluster pfSense à deux nœuds (CARP + pfsync + XMLRPC + VIP + Kea DHCP HA)
sur un seul hôte KVM modeste peut-il offrir un **basculement avec état et
mesurable** — durée d'interruption quantifiée et survie des sessions
établies — lors d'une maintenance planifiée, d'une coupure électrique
simulée et de pannes de liens uniques ?

## Hypothèses (formulées avant les résultats)

- **H1 (temporisation CARP) :** avec advbase 1 / skew primaire 1, le
  basculement planifié (mode maintenance) comme non planifié (arrêt
  électrique) se termine avec une interruption ping médiane ≤ 3 s à un
  intervalle de ping de 0,2 s.
- **H2 (persistance d'état) :** avec pfsync activé, une session SSH établie
  et un flux TCP iperf3 survivent à l'arrêt de FW1 ; avec pfsync désactivé
  (ablation), ils cassent. CARP seul ne préserve pas les sessions.
- **H3 (NAT/VIP) :** le NAT sortant vers la VIP CARP WAN maintient le trafic
  de retour après basculement ; un NAT vers l'IP WAN physique le bloquerait.
- **H4 (localisation de panne) :** perdre le lien LAN ou WAN rétrograde FW1
  (toutes les VIP suivent) ; perdre uniquement SYNC ne déplace pas les VIP
  mais fige la réplication d'état et de configuration (risque de secondaire
  obsolète).

## Règles de conception expérimentale

1. **État stable d'abord.** Un run ne démarre qu'après 30 s avec : FW1
   MASTER, FW2 BACKUP, les deux Filter Host IDs visibles, Kea HA des deux
   côtés en ligne, pings propres.
2. **Restauration par snapshot.** Restaurer `services-ready` (CE 2.9.2) avant
   chaque run ; E04 utilise son propre snapshot dérivé
   `services-ready-pfsync-off`. `ha-working` n'est conservé que comme point de
   retour pré-mise à niveau 2.7.2.
3. **Une variable indépendante par expérience** (voir chaque protocole E0X).
4. **Répétitions :** n=5 en exploration ; n=10 pour les expériences de
   temporisation (E02, E03, E08). Rapporter médiane / IQR / min / max —
   jamais un run anecdotique unique.
5. **Preuves append-only.** Journaux bruts, pcap et `metadata.json`
   (heure UTC, versions, SHA-256 de la config, nom du snapshot, commit git)
   par run dans `results/raw/<run-id>/`. Une correction = un nouvel run-id.
6. **Terminologie (ACM) :** répétabilité = même équipe/même setup ;
   réplicabilité = équipe différente/même setup ; reproductibilité =
   équipe différente/setup différent. Les artefacts visent la réplicabilité.

## Portes de construction (aucune porte ne peut être sautée)

| Porte | Critère |
|---|---|
| G0 hôte | KVM/libvirt présents ; inventaire consigné ; espace disque revérifié |
| G1 ponts | `br-lan/br-sync/br-cloud` + shim persistants ; conteneur jetable joignable en LAN et cloud |
| G2 FW1/FW2 de référence | Installations fraîches, ordre d'interfaces identique, ping SYNC dans les deux sens |
| G3 pfsync | Les deux Filter Host IDs dans le statut de synchronisation des deux nœuds |
| G4 XMLRPC | Un alias créé sur FW1 apparaît sur FW2 |
| G5 CARP | FW1 MASTER / FW2 BACKUP pour les deux VIP ; ni INIT ni double-MASTER |
| G6 services | Bail via la VIP ; Kea HA en ligne ; NAT via la VIP WAN ; le client atteint Internet + web |
| G7 harnais | E01 s'exécute seule de bout en bout |

## Menaces pour la validité (à revisiter dans le rapport)

Gigue temporelle de virtualisation ; contention CPU de l'hôte ; double NAT
sur le chemin WAN (NAT VIP pfSense, puis masquerade hôte) ; absence de
switch physique/de FAI ; petits échantillons ; granularité de ping de
0,2 s ; comportement des ponts KVM vs déploiements physiques (validité
externe).

## Sources

- Netgate pfSense Docs — Haute disponibilité, recette HA, vérification du
  basculement, HA en environnements virtuels, dépannage HA.
- Docker Docs — pilote macvlan (limite de communication avec l'hôte,
  contournement par shim).
- libvirt — format XML réseau (`type='bridge'` vs macvtap ;
  `macTableManager`).
- Bajpai et al., *Dagstuhl Beginners Guide to Reproducibility for
  Experimental Networking Research* (arXiv:1902.02165).
- Collection Ansible `pfsensible.core` (modules HA/VIP/DHCP-HA ; handler de
  synchronisation).
