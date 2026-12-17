# Sujet 8 — Haute disponibilité pfSense (CARP / pfsync / VIP)

<!-- Squelette du rapport final (FR). Jumeau anglais : main.en.md. Les figures
     sont partagées ; les légendes/axes sont traduits par version. Remplir
     depuis les artefacts des runs dans results/raw/<run-id>/ — jamais de
     mémoire. -->

| Champ | Valeur |
|---|---|
| Cours | [TODO : code et intitulé du cours] |
| Enseignant | [TODO : nom de l'enseignant] |
| Membres du groupe (nom — matricule) | [TODO : une ligne par membre ayant contribué] |
| Date de remise | [TODO : AAAA-MM-JJ] |
| Lab testé | pfSense CE 2.9.2-RELEASE (FreeBSD 16.0-CURRENT), paire HA à deux nœuds sur KVM/libvirt |
| Vidéo (3 min max) | [TODO : URL] |
| Validation de l'enseignant | [TODO : écarts d'équivalence D1/D2 et remise finale] |

## Résumé

Ce rapport documente un laboratoire de haute disponibilité pfSense à deux nœuds construit pour le Sujet 8. La paire tourne en machines virtuelles KVM/libvirt avec trois segments (WAN/cloud, LAN et un lien SYNC isolé) et met en œuvre des VIP CARP, la synchronisation d'état pfsync, la synchronisation de configuration XMLRPC et la haute disponibilité DHCP Kea ; les services web, DNS, syslog, client et attaque tournent en conteneurs macvlan sur les mêmes segments L2. Le travail suit un protocole fixé avant la mesure : porte d'état stable de 30 s, restauration de snapshot avant chaque run, injection de panne à variable unique, n=5 en exploration et n=10 pour les expériences de temporisation, et preuves append-only avec métadonnées et hachages SHA-256 par run. Les expériences E01–E08 couvrent la synchronisation de base, le basculement planifié et non planifié, l'ablation pfsync (hors périmètre), l'asymétrie de perte de lien, la HA DHCP, le port-forwarding sur la VIP WAN et la temporisation CARP. Les résultats quantitatifs sont rapportés en section 5 à partir des preuves brutes sous `results/raw/` ; [TODO : phrase de résultat principal une fois la section 5 complète].

## 1. Introduction et questions de recherche

### 1.1 Contexte

La haute disponibilité d'un pare-feu à états n'est pas seulement « une deuxième machine » : l'adresse partagée doit suivre (CARP), l'état des connexions doit suivre (pfsync) et la configuration doit rester identique (XMLRPC). L'énoncé impose la topologie de base (switch virtuel, client Windows, Kali, serveur web, serveur AD/DNS, monitoring Elastic et serveur Linux) plus un second pare-feu en parallèle, tous deux connectés au switch virtuel et au cloud. Ce lab conserve le cœur pare-feu en pleine fidélité et remplace les machines satellites par des conteneurs sur les mêmes segments (§4.4).

### 1.2 Question de recherche

> Un cluster pfSense à deux nœuds (CARP + pfsync + XMLRPC + VIP + Kea DHCP HA) sur un seul hôte KVM modeste peut-il offrir un **basculement avec état et mesurable** — durée d'interruption quantifiée et survie des sessions établies — lors d'une maintenance planifiée, d'une coupure électrique non planifiée et de pannes de liens uniques ?

### 1.3 Hypothèses (fixées avant les résultats)

- **H1 (temporisation CARP).** Avec advbase 1 et skew primaire 1, le basculement planifié (mode maintenance) comme non planifié (arrêt électrique) se termine avec une interruption ping médiane ≤ 3 s à un intervalle de ping de 0,2 s.
- **H2 (persistance d'état).** Avec pfsync activé, une session SSH établie et un flux TCP iperf3 survivent à l'arrêt de FW1 ; avec pfsync désactivé (ablation), ils cassent. CARP seul ne préserve pas les sessions. (E04 est hors périmètre ; voir §3.6.)
- **H3 (NAT/VIP).** Le NAT sortant vers la VIP CARP WAN maintient le trafic de retour après basculement ; un NAT vers l'IP WAN physique le bloquerait.
- **H4 (localisation de panne).** Perdre le lien LAN ou WAN rétrograde FW1 (toutes les VIP suivent) ; perdre uniquement SYNC ne déplace pas les VIP mais fige la réplication d'état et de configuration (risque de secondaire obsolète).

### 1.4 Contributions

1. Un lab HA à deux nœuds reproductible et documenté sur du matériel KVM courant.
2. Un contrat de preuve bilingue : chaque chiffre rapporté remonte à un répertoire de run immuable.
3. Un ensemble d'expériences protocolisées E01–E08 avec hypothèses explicites et statistiques de distribution.

## 2. Contexte

### 2.1 CARP, VHID et VIP

CARP (Common Address Redundancy Protocol) permet à un groupe d'hôtes de partager une adresse IP virtuelle (VIP). Chaque groupe CARP a un identifiant d'hôte virtuel (VHID) ; le nœud qui annonce l'intervalle effectif le plus court devient MASTER et possède la VIP, les autres sont BACKUP. `advbase` (secondes entre annonces) et `advskew` (décalage de préférence, en 1/256 s) règlent la temporisation : le primaire utilise advbase 1 / skew 1, le secondaire dérive ≈101, si bien que le primaire est préféré mais que le secours détecte sa perte en quelques annonces.

### 2.2 pfsync

pfsync réplique la table d'états de pf et ses changements sur une interface dédiée, afin que le secours reprenne les sessions TCP établies, les mappings NAT et les autres états sans les réinitialiser. CARP déplace l'adresse ; pfsync déplace l'état derrière elle. Sans pfsync, les sessions qui arrivent sur le nouveau MASTER sont inconnues et sont abandonnées ou réinitialisées.

### 2.3 Synchronisation de configuration XMLRPC

pfSense copie la configuration (alias, règles de pare-feu, VIP, NAT, DHCP, …) du primaire vers le secondaire via XMLRPC ; ce lab ne synchronise que depuis FW1. pfsync gère l'état d'exécution, XMLRPC la configuration. Un nœud allumé mais qui ne reçoit plus la configuration est un secours obsolète, même s'il affiche encore BACKUP.

### 2.4 HA DHCP Kea

Kea DHCPv4 avec le hook HA fonctionne en hot-standby : le primaire sert les baux, le standby suit via une connexion HA dédiée (TCP 8765 sur le lien SYNC ici), et un client peut encore obtenir un bail du nœud restant après détection de partner-down. L'étendue LAN annonce la VIP CARP comme passerelle et serveur DNS, si bien que les clients gardent la même configuration après basculement.

### 2.5 KVM/libvirt vs VirtualBox

L'énoncé prescrit VirtualBox. Ce lab utilise KVM/libvirt à la place (écart D1) : des ponts Linux hôte (`br-lan`, `br-cloud`, `br-sync`) portent les NIC des VM, le multicast CARP les traverse et les snapshots sont scriptables. macvtap est évité précisément parce qu'il casse la communication L2 dont CARP a besoin entre les deux VM. Les étapes de configuration pfSense sont identiques ; l'hyperviseur ne l'est pas.

### 2.6 Conteneurs macvlan

Les services satellites tournent en conteneurs Docker sur des réseaux macvlan rattachés aux mêmes ponts. Chaque conteneur reçoit une IP fixe sur le segment et est un pair des pare-feux ; des interfaces relais (shim) de l'hôte fournissent le chemin de gestion. macvlan a une limite documentée de communication avec l'hôte, d'où le contournement par shim.

### 2.7 Reproductibilité

Le protocole reprend la terminologie ACM : répétabilité (même équipe, même setup), réplicabilité (équipe différente, même setup) et reproductibilité (équipe différente, setup différent). Les artefacts visent la réplicabilité : versions figées, états snapshotés, preuves hachées et procédures bilingues, selon Bajpai et al. (*Dagstuhl Beginners Guide to Reproducibility for Experimental Networking Research*, arXiv:1902.02165).

## 3. Méthodologie

### 3.1 Porte d'état stable

Un run ne démarre qu'après le succès de `harness/check_steady_state.sh` : les deux domaines en marche ; FW1 MASTER / FW2 BACKUP sur WAN VHID2 et LAN VHID1 (ni INIT ni double-MASTER) ; Creator IDs pfsync 1 et 2 avec peers croisés, `syncdev: vtnet2` et `syncok: 1` des deux côtés ; Kea DHCPv4 actif avec écouteur TCP 8765 et session HA établie des deux côtés ; et une fenêtre de 20 pings propre vers la VIP LAN. La porte est en lecture seule et échoue fermée (fail-closed).

### 3.2 Discipline de snapshots

Avant chaque run, les deux nœuds sont restaurés au point de paire `services-ready` (CE 2.9.2), un checkpoint disque uniquement, VM éteintes, pris après la porte de services. E04 aurait utilisé un snapshot dérivé `services-ready-pfsync-off`. `ha-working` n'est conservé que comme point de retour 2.7.2 avant mise à niveau. Les points de paire se restaurent sur les deux nœuds ou pas du tout.

### 3.3 Injection de panne

`harness/inject_fault.sh` est sûr par défaut (dry-run) ; `--apply` exige `LAB_CONFIRM=YES` et n'utilise que les actions documentées : mode maintenance CARP (basculement planifié), `virsh destroy` (perte de courant non planifiée) et `domif-setlink` de libvirt (arrachage des câbles LAN/WAN/SYNC). Chaque action a un chemin de restauration documenté, et le harnais ne demande aucun root sur l'hôte.

### 3.4 Politique de preuve et runs append-only

Chaque run est un répertoire `results/raw/<run-id>/` nommé `YYYYMMDDTHHMMSSZ-e0X-rNN`, avec un `metadata.json` validé par un schéma JSON : début UTC, opérateur, versions, SHA-256 de la configuration par nœud, nom du snapshot, commit git, champs optionnels panne/profil et SHA-256 de chaque artefact. Les runs existants sont immuables ; une correction est un nouveau run-id. Les grosses captures pcap restent sur l'hôte, hachage et taille enregistrés. La CI applique le schéma et la règle append-only.

### 3.5 Métriques et statistiques

La variable dépendante principale est la durée d'interruption, mesurée par des pings horodatés à 0,2 s (nombre de pings perdus × intervalle, de la première à la dernière perte). Autres métriques : transitions de rôle CARP, valeurs de demotion, compteurs pfsync/table d'états, délai de propagation d'un alias XMLRPC, temps de bail DHCP et options annoncées, et taux de succès HTTP. Chaque condition est résumée par médiane, IQR, min et max sur ses répétitions, jamais par un run unique.

### 3.6 Synthèse des protocoles d'expérience (E01–E08)

| Exp. | Question | Variable indépendante / panne | n | Hyp. | Statut |
|---|---|---|---|---|---|
| E01 | État stable et latence de synchro XMLRPC | créer/supprimer un alias sur FW1 | 5 | H0-baseline | Protocolisé ; collecte de preuves en cours |
| E02 | Basculement planifié (maintenance) | entrée/sortie du mode maintenance CARP sur FW1 | 10 | H1 | Collecte de preuves en cours |
| E03 | Basculement non planifié (coupure) | `virsh destroy` puis `start` FW1 | 10 | H1 | Collecte de preuves en cours |
| E04 | Ablation pfsync (basculement avec état) | pfsync ON/OFF × arrêt de FW1 | 5/cellule | H2 | **Hors périmètre par décision des mainteneurs ; non exécuté** [TODO : citer la décision/l'issue] |
| E05 | Asymétrie de perte de lien (LAN/WAN/SYNC) | lien libvirt down/up sur FW1 | 5/cellule | H4 | Collecte de preuves en cours |
| E06 | Basculement DHCP Kea HA | FW1 allumé vs éteint au renouvellement | 5/cellule | H6 | Collecte de preuves en cours |
| E07 | Continuité du port-forward VIP WAN | FW1 allumé vs éteint, 60 s | 5 (+1 témoin) | H7 | Collecte de preuves en cours |
| E08 | Sensibilité à la temporisation CARP | profils A/B (C ponctuel) | 10/10/5 | H8 | **Étude optionnelle (P2)**, incluse seulement si E01–E07 sont complets ou hors périmètre |

Le protocole d'E04 reste dans `experiments/E04/README.fr.md` pour la traçabilité ; il ne fait pas partie des résultats mesurés de ce rapport. E08 est une étude optionnelle et ne remplace jamais une expérience requise.

### 3.7 Menaces pour la validité

Gigue temporelle de virtualisation et contention CPU de l'hôte (un seul hôte à 4 CPU) ; double NAT sur le chemin WAN (NAT VIP pfSense, puis masquerade hôte) ; absence de switch physique, de FAI ou de coupure réelle ; petits échantillons ; granularité de ping de 0,2 s ; comportement des ponts KVM et satellites conteneurisés différent d'un déploiement physique ou VirtualBox (validité externe). Les résultats valent pour la configuration et le couple de versions de ce lab, pas pour tout déploiement pfSense.

## 4. Architecture et implémentation

### 4.1 Topologie de la paire

Deux domaines KVM, FW1 (primaire) et FW2 (secondaire), avec trois NIC chacun dans un ordre identique WAN / LAN / OPT1=SYNC, rattachés à `br-cloud`, `br-lan` et `br-sync`. `br-sync` est isolé (pare-feux seulement, aucune interface hôte). L'hôte fournit un `lan-shim` (10.10.20.2, gestion) et un `cloud-shim` (10.10.10.1, passerelle/NAT WAN). [TODO : figure de topologie]

### 4.2 Plan d'adressage

| Réseau | Sous-réseau | Pont hôte | Passerelle | DHCP |
|---|---|---|---|---|
| CLOUD (côté WAN) | `10.10.10.0/24` | `br-cloud` | `10.10.10.1` (cloud-shim, NAT hôte) | désactivé |
| LAN | `10.10.20.0/24` | `br-lan` | `10.10.20.254` (VIP CARP) | pfSense Kea HA, plage `10.10.20.150-199` |
| SYNC | `172.16.20.0/30` | `br-sync` | aucune | désactivé |

| Équipement | WAN | LAN | SYNC | Ordre d'interfaces |
|---|---|---|---|---|
| FW1 (primaire) | `10.10.10.11/24` | `10.10.20.252/24` | `172.16.20.1/30` | wan, lan, opt1=SYNC |
| FW2 (secondaire) | `10.10.10.12/24` | `10.10.20.253/24` | `172.16.20.2/30` | wan, lan, opt1=SYNC |
| VIP CARP LAN | — | `10.10.20.254/24` VHID 1 | — | passerelle + DNS des clients LAN |
| VIP CARP WAN | `10.10.10.254/24` VHID 2 | — | — | adresse de traduction du NAT sortant |

Annonces CARP : base 1 s, skew 1 sur FW1 (XMLRPC dérive ≈101 sur FW2). Filter Host IDs : FW1=1, FW2=2. Les peers pfsync sont croisés (FW1→`.2`, FW2→`.1`) ; la cible de synchronisation XMLRPC n'existe que sur FW1. La VIP LAN est l'adresse `.254` prescrite par l'énoncé pour le pare-feu.

### 4.3 Conteneurs satellites

Services cœur sur `br-lan` : `web` nginx `.10`, `dns` dnsmasq `.11`, `syslog` `.12`, `client` Alpine `.100` ; `kali` `.101` relève du profil `attack` ; `cloud-tester` `10.10.10.100` est sur `br-cloud`. Optionnels, éteints par défaut : VM `linuxsrv` `.13` et `elasticsearch` `.14` (profil `elastic`). Les images sont figées par digest ; six conteneurs tournent à leurs IP fixes avec RestartCount 0, et la matrice de connectivité rapporte 26/26 PASS.

### 4.4 Matrice d'équivalence et écarts acceptés

| Élément de l'énoncé | Remplacement hybride | Fidélité | Limite connue |
|---|---|---|---|
| NGFW pfSense (×2 en HA) | 2 VM pfSense KVM | Totale | KVM, pas VirtualBox (D1) |
| Switch virtuel | Ponts Linux `br-lan`/`br-cloud`/`br-sync` | Équivalent L2 | Géré par l'hôte, pas VirtualBox |
| Serveur web | Conteneur `web` nginx `.10` | Équivalente pour HTTP | — |
| Serveur AD/DNS | Conteneur `dns` dnsmasq `.11` | Partielle | Pas d'Active Directory/Kerberos (D2) |
| Monitoring Elastic | `syslog` `.12` (+ profil Elastic optionnel) | Partielle par défaut | Elastic complet seulement à la demande |
| Cliente Windows 10 | `client` Alpine `.100` (+ VM Win10 optionnelle) | Partielle | Pas de pile Windows sauf si la VM démarre |
| VM d'attaque Kali | Conteneur d'outils `kali` `.101` | Équivalente en CLI | Pas d'interface graphique |
| Serveur Linux | Conteneurs de l'hôte + VM `linuxsrv` `.13` optionnelle | Équivalente pour les tests | — |

**D1 (KVM au lieu de VirtualBox)** et **D2 (conteneur DNS au lieu d'AD)** ont été confirmés acceptables pour le Sujet 8 par l'enseignant le 2026-12-15. [TODO : joindre ou citer la confirmation écrite si disponible.]

### 4.5 Portes de construction G0–G7

| Porte | Critère | Statut |
|---|---|---|
| G0 hôte | KVM/libvirt présents ; inventaire ; espace disque | Passée 2026-12-15 |
| G1 ponts | `br-*` + shims persistants ; conteneurs joignables | Passée : persistance après reboot 2026-12-16, joignabilité conteneurs 2026-12-17 (26/26) |
| G2 FW1/FW2 de référence | Installations fraîches ; ordre d'interfaces identique ; ping SYNC dans les deux sens | Passée 2026-12-15 |
| G3 pfsync | Les deux Filter Host IDs dans le statut de synchronisation | Passée 2026-12-16 |
| G4 XMLRPC | Un alias sur FW1 apparaît sur FW2 | Passée 2026-12-16 (sonde 3,753 s, rerun 3,5 s, limite 10 s) ; journal E01 à ajouter en section 5 |
| G5 CARP | FW1 MASTER / FW2 BACKUP ; ni INIT ni double-MASTER | Passée 2026-12-16 |
| G6 services | Bail via la VIP ; Kea HA ; NAT via VIP WAN ; Internet + web | Passée 2026-12-17 |
| G7 harnais | E01 s'exécute seule de bout en bout | Harnais vérifié 2026-12-17 (porte d'état stable, injecteur, clés SSH, collecteur) ; collecte des preuves E01–E08 en cours, rapportée en section 5 |

### 4.6 Versions et déploiement

Les deux nœuds tournent sous pfSense CE 2.9.2-RELEASE sur FreeBSD 16.0-CURRENT, avec Kea DHCPv4 HA et Unbound sur la VIP LAN. L'hôte tourne sous Ubuntu 24.04.5, libvirt 10.0.0, Docker 29.10.1, ansible-core 2.22.1 et pfsensible.core 0.8.0. La paire a été mise à niveau sur place depuis 2.7.2 (FW2 d'abord, puis FW1 en maintenance CARP) ; `ha-working` est le point de retour 2.7.2 et `services-ready` la référence 2.9.2 de tous les runs. L'inventaire complet est en annexe B.

## 5. Résultats

> Squelette : remplir chaque ligne uniquement depuis les artefacts de `results/raw/<run-id>/` (`metadata.json`, journaux, pcap) et lister les run-ids. Ne jamais recopier des chiffres de mémoire ou d'un autre run. E04 est hors périmètre ; E08 seulement s'il est exécuté.

| Exp. | Hypothèse | Runs (run-ids) | Métrique principale : médiane / IQR / min / max | Verdict |
|---|---|---|---|---|
| E01 | H0-baseline | [TODO] | Latence de synchro d'alias : [TODO] s | [TODO] |
| E02 | H1 | [TODO] | Interruption (basculement / retour) : [TODO] s | [TODO] |
| E03 | H1 | [TODO] | Interruption (coupure / retour) : [TODO] s | [TODO] |
| E04 | H2 | Hors périmètre — aucun run | — | Non mesuré |
| E05 | H4 | [TODO] | Transitions par VIP, demotion : [TODO] | [TODO] |
| E06 | H6 | [TODO] | Temps de renouvellement, options offertes : [TODO] | [TODO] |
| E07 | H7 | [TODO] | Taux de succès HTTP, interruption : [TODO] | [TODO] |
| E08 | H8 | [TODO] (optionnel) | Interruption et cadence de battements par profil : [TODO] | [TODO] |

Figures (partagées EN/FR ; légendes traduites) : [TODO : chronologie de synchro E01, distributions d'interruption E02/E03, chronologies d'état E05, chronologie de bail E06, chronologie HTTP E07, comparaison des profils E08].

## 6. Discussion

Cadrage seulement ; les valeurs mesurées sont en section 5.

### 6.1 Basculement planifié vs non planifié (E02 vs E03)

Le basculement planifié devrait être au moins aussi rapide et plus déterministe que la coupure : le mode maintenance rétrograde FW1 immédiatement, alors qu'une coupure doit attendre la perte des annonces. Les distributions de la section 5 testent cette attente : [TODO : verdict].

### 6.2 Ce que pfsync apporte réellement (E04)

H2 prédit que sans pfsync une session établie casse même si CARP bascule toujours. E04 est hors périmètre : ce rapport ne revendique donc pas le résultat d'ablation ; la survie des sessions au basculement reste non mesurée ici (voir §7). [TODO : si E04 est réintégré, comparer les cellules ON/OFF.]

### 6.3 Localisation de panne (E05)

H4 prédit que la perte LAN ou WAN rétrograde FW1 et déplace toutes les VIP, tandis que la perte SYNC laisse les VIP en place mais fige la réplication et crée un secours obsolète. Les transitions par VIP et les valeurs de demotion de la section 5 testent cette asymétrie : [TODO : verdict].

### 6.4 Économie du réglage temporel (E08)

H8 prédit que l'interruption croît avec advbase et que la cadence des battements diminue de moitié du profil A au profil B, tandis que le skew du primaire règle surtout la préemption, pas la détection par le secours. E08 est optionnel : [TODO : verdict si mesuré].

## 7. Limites et validité

- **Validité interne :** un seul hôte KVM, temporisation virtuelle, petits échantillons (n=5/10), granularité de ping de 0,2 s et pannes déclenchées par l'opérateur. Mitigations : porte d'état stable, protocole pré-enregistré, remise à snapshot et rapport de distributions.
- **Validité externe :** ponts KVM/libvirt plutôt que VirtualBox, satellites conteneurisés plutôt que VM Windows/AD/Elastic (écarts acceptés D1/D2), double NAT sur le chemin WAN et absence de switch physique, de FAI ou de coupure réelle. Les conclusions valent pour cette topologie et ce couple de versions.
- **Validité de construit :** le ping vers la VIP LAN mesure l'accessibilité, pas le succès applicatif ; la question de survie des sessions d'E04 étant hors périmètre, la persistance d'état n'est pas mesurée directement dans ce rapport.
- [TODO : ajouter les limites révélées par les données de la section 5.]

## 8. Conclusion

[TODO : un paragraphe rappelant la question, les constats appuyés par la section 5 et si H1–H4 ont été soutenues.] Le laboratoire lui-même est complet et reproductible : la paire tourne en CE 2.9.2 avec CARP, pfsync, XMLRPC et Kea HA, et le harnais impose l'état stable et des preuves append-only.

## Annexes

A. Extraits de procédures · B. Inventaire des versions · C. Hashes des artefacts (SHA-256) · D. Glossaire (FR/EN)

### A. Extraits de procédures

Commandes de collecte, de snapshot et de panne : `docs/fr/runbooks/harness.md`, `snapshot-restore.md` et `failover.md`.

### B. Inventaire des versions

pfSense CE 2.9.2-RELEASE / FreeBSD 16.0-CURRENT ; Kea DHCPv4 HA ; Unbound ; libvirt 10.0.0 ; Ubuntu 24.04.5 ; Docker 29.10.1 ; ansible-core 2.22.1 ; pfsensible.core 0.8.0. [TODO : réglages exacts vCPU/RAM/disque des VM depuis le XML des domaines.]

### C. Hashes des artefacts (SHA-256)

Les hashes par run sont dans `results/raw/<run-id>/metadata.json` ; les hashes de configuration sont dans le journal de construction, jamais `config.xml`. [TODO : tableau récapitulatif des run-ids et des hashes de métadonnées.]

### D. Glossaire (FR/EN)

Voir `docs/fr/glossary.md` / `docs/en/glossary.md` : basculement = failover, adresse IP virtuelle = Virtual IP, table d'états = state table, cerveau coupé en deux = split-brain, état stable = steady state.
