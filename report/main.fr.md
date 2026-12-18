# Sujet 8 — Haute disponibilité pfSense (CARP / pfsync / VIP)

<!-- Rapport final (FR). Jumeau anglais : main.en.md. Figures partagées ;
     les chiffres proviennent de results/raw/<run-id>/. -->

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

Ce rapport documente un laboratoire de haute disponibilité pfSense à deux nœuds construit pour le Sujet 8. La paire tourne en machines virtuelles KVM/libvirt sur trois segments (WAN/cloud, LAN et un lien SYNC isolé) et combine VIP CARP, synchronisation d'état pfsync, synchronisation de configuration XMLRPC et haute disponibilité DHCP Kea ; les services web, DNS, syslog, client et attaque tournent en conteneurs macvlan sur les mêmes segments L2. Le protocole a été fixé avant la mesure : porte d'état stable, restauration de snapshot avant chaque run, injection de panne à variable unique, n=5 en exploration, n=10 pour les expériences de temporisation et preuves append-only avec métadonnées et hachages SHA-256 par run. Les expériences E01–E08 couvrent la synchronisation de base, le basculement planifié et non planifié, l'ablation pfsync, l'asymétrie de perte de lien, la HA DHCP, le port-forwarding sur la VIP WAN et la temporisation CARP.

**Résultats marquants**

- **Le basculement planifié est transparent ; la coupure ne l'est pas.** E02 n'a perdu aucun ping à l'échantillonnage 0,2 s, alors qu'E03 a coûté une interruption médiane de 2,920 s (LAN) / 3,025 s (WAN), FW2 prenant la relève en 3,066 s.
- **pfsync rend le basculement avec état.** E04 a maintenu une session SSH et un flux iperf3 dans 5/5 runs ON (FW2 conservant 10 états correspondants) et a cassé les deux dans 5/5 runs OFF (0 état), alors que la VIP basculait toujours.
- **La localisation de la panne et le comportement des services comptent.** La perte du lien WAN a infirmé l'attente de H4 « toutes les VIP suivent » ; Kea DHCP HA a quand même accordé un bail valide après l'attente partner-down d'environ 60 s ; le port-forwarding sur la VIP WAN a survécu au basculement, contrairement à une liaison sur l'IP physique.
- **La temporisation se règle à un prix.** Doubler advbase a presque doublé l'interruption (2,817 s → 5,207 s) ; une hausse du skew a ajouté une pénalité de prise de relève plus petite mais mesurable (~0,30 s).

## 1. Introduction et questions de recherche

### 1.1 Contexte

**Le problème.** La haute disponibilité d'un pare-feu à états n'est pas seulement « une deuxième machine » : l'adresse partagée doit suivre (CARP), l'état des connexions doit suivre (pfsync) et la configuration doit rester identique (XMLRPC).

**Laboratoire hybride.** L'énoncé impose la topologie de base (switch virtuel, client Windows, Kali, serveur web, serveur AD/DNS, monitoring Elastic et serveur Linux) plus un second pare-feu en parallèle, tous deux connectés au switch virtuel et au cloud. Ce lab conserve le cœur pare-feu en pleine fidélité et remplace les machines satellites par des conteneurs sur les mêmes segments (§4.4).

### 1.2 Question de recherche

> Un cluster pfSense à deux nœuds (CARP + pfsync + XMLRPC + VIP + Kea DHCP HA) sur un seul hôte KVM modeste peut-il offrir un **basculement avec état et mesurable** — durée d'interruption quantifiée et survie des sessions établies — lors d'une maintenance planifiée, d'une coupure électrique non planifiée et de pannes de liens uniques ?

### 1.3 Hypothèses (fixées avant les résultats)

- **H1 (temporisation CARP).** Avec advbase 1 et skew primaire 1, le basculement planifié (mode maintenance) comme non planifié (arrêt électrique) se termine avec une interruption ping médiane ≤ 3 s à un intervalle de ping de 0,2 s.
- **H2 (persistance d'état).** Avec pfsync activé, une session SSH établie et un flux TCP iperf3 survivent à l'arrêt de FW1 ; avec pfsync désactivé (ablation), ils cassent. CARP seul ne préserve pas les sessions. (E04, §5.4.)
- **H3 (NAT/VIP).** Le NAT sortant vers la VIP CARP WAN maintient le trafic de retour après basculement ; un NAT vers l'IP WAN physique le bloquerait.
- **H4 (localisation de panne).** Perdre le lien LAN ou WAN rétrograde FW1 (toutes les VIP suivent) ; perdre uniquement SYNC ne déplace pas les VIP mais fige la réplication d'état et de configuration (risque de secondaire obsolète).

Chaque hypothèse correspond à des expériences protocolisées ; les verdicts figurent en §5 et sont récapitulés en §8.

### 1.4 Contributions

1. Un lab HA à deux nœuds reproductible et documenté sur du matériel KVM courant.
2. Un contrat de preuve bilingue : chaque chiffre rapporté remonte à un répertoire de run immuable.
3. Un ensemble d'expériences protocolisées E01–E08 avec hypothèses explicites et statistiques de distribution.

**Guide de lecture.** Les sections 2–4 couvrent le contexte, la méthodologie et l'architecture ; la §5 rapporte chaque expérience avec ses figures ; la §6 discute les résultats ; la §7 borne la validité ; la §8 note les hypothèses.

## 2. Contexte

### 2.1 CARP, VHID et VIP

**IP virtuelle partagée.** CARP (Common Address Redundancy Protocol) permet à un groupe d'hôtes de partager une adresse IP virtuelle (VIP). Chaque groupe CARP a un identifiant d'hôte virtuel (VHID) ; le nœud qui annonce l'intervalle effectif le plus court devient MASTER et possède la VIP, les autres sont BACKUP. `advbase` (secondes entre annonces) et `advskew` (décalage de préférence, en 1/256 s) règlent la temporisation : le primaire utilise advbase 1 / skew 1, le secondaire dérive ≈101, si bien que le primaire est préféré mais que le secours détecte sa perte en quelques annonces.

### 2.2 pfsync

**Migration de l'état.** pfsync réplique la table d'états de pf et ses changements sur une interface dédiée, afin que le secours reprenne les sessions TCP établies, les mappings NAT et les autres états sans les réinitialiser. CARP déplace l'adresse ; pfsync déplace l'état derrière elle. Sans pfsync, les sessions qui arrivent sur le nouveau MASTER sont inconnues et sont abandonnées ou réinitialisées.

### 2.3 Synchronisation de configuration XMLRPC

**Cohérence de configuration.** pfSense copie la configuration (alias, règles de pare-feu, VIP, NAT, DHCP, …) du primaire vers le secondaire via XMLRPC ; ce lab ne synchronise que depuis FW1. pfsync gère l'état d'exécution, XMLRPC la configuration. Un nœud allumé mais qui ne reçoit plus la configuration est un secours obsolète, même s'il affiche encore BACKUP.

### 2.4 HA DHCP Kea

**Continuité DHCP.** Kea DHCPv4 avec le hook HA fonctionne en hot-standby : le primaire sert les baux, le standby suit via une connexion HA dédiée (TCP 8765 sur le lien SYNC ici), et un client peut encore obtenir un bail du nœud restant après détection de partner-down. L'étendue LAN annonce la VIP CARP comme passerelle et serveur DNS, si bien que les clients gardent la même configuration après basculement.

### 2.5 KVM/libvirt vs VirtualBox

**Écart D1.** L'énoncé prescrit VirtualBox. Ce lab utilise KVM/libvirt à la place (écart D1) : des ponts Linux hôte (`br-lan`, `br-cloud`, `br-sync`) portent les NIC des VM, le multicast CARP les traverse et les snapshots sont scriptables. macvtap est évité précisément parce qu'il casse la communication L2 dont CARP a besoin entre les deux VM. Les étapes de configuration pfSense sont identiques ; l'hyperviseur ne l'est pas.

### 2.6 Conteneurs macvlan

**Services satellites.** Ils tournent en conteneurs Docker sur des réseaux macvlan rattachés aux mêmes ponts. Chaque conteneur reçoit une IP fixe sur le segment et est un pair des pare-feux ; des interfaces relais (shim) de l'hôte fournissent le chemin de gestion. macvlan a une limite documentée de communication avec l'hôte, d'où le contournement par shim.

### 2.7 Reproductibilité

**Objectif de reproductibilité.** Le protocole reprend la terminologie ACM : répétabilité (même équipe, même setup), réplicabilité (équipe différente, même setup) et reproductibilité (équipe différente, setup différent). Les artefacts visent la réplicabilité : versions figées, états snapshotés, preuves hachées et procédures bilingues, selon Bajpai et al. (*Dagstuhl Beginners Guide to Reproducibility for Experimental Networking Research*, arXiv:1902.02165).

## 3. Méthodologie

### 3.1 Porte d'état stable

Un run ne démarre qu'après le succès de `harness/check_steady_state.sh` (17/17 contrôles) :

- les deux domaines en marche ;
- FW1 MASTER / FW2 BACKUP sur WAN VHID2 et LAN VHID1, sans INIT ni double-MASTER ;
- Creator IDs pfsync 1 et 2, peers croisés, `syncdev: vtnet2` et `syncok: 1` des deux côtés ;
- Kea DHCPv4 actif avec écouteur TCP 8765 et session HA établie des deux côtés ;
- une fenêtre de 20 pings propre vers la VIP LAN.

La porte est en lecture seule et échoue fermée (fail-closed).

### 3.2 Discipline de snapshots

Avant chaque run, les deux nœuds sont restaurés au point de paire `services-ready` (CE 2.9.2), un checkpoint disque uniquement, VM éteintes, pris après la porte de services. La cellule ON d'E04 utilise `services-ready` ; sa cellule OFF utilise un snapshot dérivé `services-ready-pfsync-off` (pfsync désactivé sur les deux nœuds, porte d'état stable lancée avec `STEADY_STATE_PFSYNC=off`). `ha-working` n'est conservé que comme point de retour 2.7.2 avant mise à niveau. Les points de paire se restaurent sur les deux nœuds ou pas du tout.

### 3.3 Injection de panne

`harness/inject_fault.sh` est sûr par défaut (dry-run) ; `--apply` exige `LAB_CONFIRM=YES` et n'utilise que les actions documentées : mode maintenance CARP (basculement planifié), `virsh destroy` (perte de courant non planifiée) et `domif-setlink` de libvirt (arrachage des câbles LAN/WAN/SYNC). Chaque action a un chemin de restauration documenté, et le harnais ne demande aucun root sur l'hôte.

### 3.4 Politique de preuve et runs append-only

Chaque run est un répertoire `results/raw/<run-id>/` nommé `YYYYMMDDTHHMMSSZ-e0X-rNN`, avec un `metadata.json` validé par un schéma JSON : début UTC, opérateur, versions, SHA-256 de la configuration par nœud, nom du snapshot, commit git, champs optionnels panne/profil et SHA-256 de chaque artefact. Les runs existants sont immuables ; une correction est un nouveau run-id. Les grosses captures pcap restent sur l'hôte, hachage et taille enregistrés. La CI applique le schéma et la règle append-only.

### 3.5 Métriques et statistiques

La variable dépendante principale est la durée d'interruption, mesurée par des pings horodatés à 0,2 s (nombre de pings perdus × intervalle, de la première à la dernière perte). Autres métriques : transitions de rôle CARP, valeurs de demotion, compteurs pfsync/table d'états, délai de propagation d'un alias XMLRPC, temps de bail DHCP et options annoncées, et taux de succès HTTP. Chaque condition est résumée par médiane, IQR, min et max sur ses répétitions, jamais par un run unique.

### 3.6 Synthèse des protocoles d'expérience (E01–E08)

| Exp. | Question | Variable indépendante / panne | n | Hyp. | Statut |
|---|---|---|---|---|---|
| E01 | État stable et latence de synchro XMLRPC | créer/supprimer un alias sur FW1 | 5 | H0-baseline | Terminée (5/5 ; §5.1) |
| E02 | Basculement planifié (maintenance) | entrée/sortie du mode maintenance CARP sur FW1 | 10 | H1 | Terminée (10/10 ; §5.2) |
| E03 | Basculement non planifié (coupure) | `virsh destroy` puis `start` FW1 | 10 | H1 | Terminée (10/10 ; §5.3) |
| E04 | Ablation pfsync (basculement avec état) | pfsync ON/OFF × arrêt de FW1 | 5/cellule | H2 | Terminée (10/10 ; §5.4) |
| E05 | Asymétrie de perte de lien (LAN/WAN/SYNC) | lien libvirt down/up sur FW1 | 5/cellule | H4 | Terminée (15 runs ; §5.5) |
| E06 | Basculement DHCP Kea HA | FW1 allumé vs éteint au renouvellement | 5/cellule | H6 | Terminée (10/10 ; §5.6) |
| E07 | Continuité du port-forward VIP WAN | FW1 allumé vs éteint, 60 s | 5 (+2 témoins) | H7 | Terminée (5 principaux + 2 témoins ; §5.7) |
| E08 | Sensibilité à la temporisation CARP | profils A/B/C | 10/10/5 | H8 | Terminée, optionnelle (25 runs ; §5.8) |

Les huit expériences E01–E08 sont mesurées (E04 a été réintégrée et exécutée le 2026-12-18). E08 est une étude optionnelle et ne remplace jamais une expérience requise.

### 3.7 Menaces pour la validité

Les principales menaces — gigue de virtualisation et contention CPU de l'hôte (un seul hôte à 4 CPU), double NAT sur le chemin WAN (NAT VIP pfSense, puis masquerade hôte), absence de switch physique, de FAI ou de panne réelle, petits échantillons, granularité de ping de 0,2 s et différences entre ponts KVM/conteneurs et déploiement physique ou VirtualBox — sont analysées en §7.

## 4. Architecture et implémentation

### 4.1 Topologie de la paire

Deux domaines KVM, FW1 (primaire) et FW2 (secondaire), avec trois NIC chacun dans un ordre identique WAN / LAN / OPT1=SYNC, rattachés à `br-cloud`, `br-lan` et `br-sync`. `br-sync` est isolé (pare-feux seulement, aucune interface hôte). L'hôte fournit un `lan-shim` (10.10.20.2, gestion) et un `cloud-shim` (10.10.10.1, passerelle/NAT WAN). La disposition de la paire et des segments est résumée dans le plan d'adressage ci-dessous.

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

**Temporisation CARP et identifiants d'état.** CARP utilise une base de 1 s et un skew de 1 sur FW1 (XMLRPC dérive ≈101 sur FW2). Les Filter Host IDs sont 1 (FW1) et 2 (FW2) ; les peers pfsync sont croisés (FW1→`.2`, FW2→`.1`) et la cible de synchronisation XMLRPC n'existe que sur FW1. La VIP LAN `.254` est l'adresse prescrite par l'énoncé pour le pare-feu.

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

**D1 (KVM au lieu de VirtualBox)** et **D2 (conteneur DNS au lieu d'AD)** ont été confirmés acceptables pour le Sujet 8 par l'enseignant le 2026-12-15 ; la décision est consignée dans le dossier M3 de l'issue #17 et `docs/fr/03-build-log.md`, et la confirmation signée fait partie de la validation finale (tableau de métadonnées).

### 4.5 Portes de construction G0–G7

| Porte | Critère | Statut |
|---|---|---|
| G0 hôte | KVM/libvirt présents ; inventaire ; espace disque | Passée 2026-12-15 |
| G1 ponts | `br-*` + shims persistants ; conteneurs joignables | Passée : persistance après reboot 2026-12-16, joignabilité conteneurs 2026-12-17 (26/26) |
| G2 FW1/FW2 de référence | Installations fraîches ; ordre d'interfaces identique ; ping SYNC dans les deux sens | Passée 2026-12-15 |
| G3 pfsync | Les deux Filter Host IDs dans le statut de synchronisation | Passée 2026-12-16 |
| G4 XMLRPC | Un alias sur FW1 apparaît sur FW2 | Passée 2026-12-16 (sonde 3,753 s, rerun 3,5 s, limite 10 s) ; E01 n=5 médiane 1,609 s création / 1,509 s suppression, max 1,740 s (§5.1) |
| G5 CARP | FW1 MASTER / FW2 BACKUP ; ni INIT ni double-MASTER | Passée 2026-12-16 |
| G6 services | Bail via la VIP ; Kea HA ; NAT via VIP WAN ; Internet + web | Passée 2026-12-17 |
| G7 harnais | E01 s'exécute seule de bout en bout | Harnais vérifié 2026-12-17 (porte d'état stable, injecteur, clés SSH, collecteur) ; E01 a tourné seule de bout en bout (n=5, §5.1) puis l'ensemble E01–E08 a tourné à travers lui (E04 réintégrée le 2026-12-18 ; E08 optionnelle), tous les résultats étant en section 5 |

### 4.6 Versions et déploiement

Les deux nœuds tournent sous pfSense CE 2.9.2-RELEASE sur FreeBSD 16.0-CURRENT, avec Kea DHCPv4 HA et Unbound sur la VIP LAN. L'hôte tourne sous Ubuntu 24.04.5, libvirt 10.0.0, Docker 29.10.1, ansible-core 2.22.1 et pfsensible.core 0.8.0. La paire a été mise à niveau sur place depuis 2.7.2 (FW2 d'abord, puis FW1 en maintenance CARP) ; `ha-working` est le point de retour 2.7.2 et `services-ready` la référence 2.9.2 de tous les runs. L'inventaire complet est en annexe B.

## 5. Résultats

> **Comment lire cette section.** Chaque chiffre provient de `results/raw/<run-id>/` (`metadata.json`, journaux, pcap). Chaque sous-section donne le protocole, les preuves mesurées, le verdict et la figure ; les plages complètes de run-ids figurent en annexe C. E08 est l'étude optionnelle, exécutée en dernier.

| Exp. | Question / hypothèse | Résultat principal | Verdict |
|---|---|---|---|
| E01 | État stable de base et synchro XMLRPC (H0-baseline) | Création d'alias 1,609 s / suppression 1,509 s médiane ; CARP/pfsync/Kea sains ; 5/5 réussis | Base satisfaite |
| E02 | Basculement planifié en maintenance (H1) | Interruption ping 0,000 s à l'échantillonnage 0,2 s ; FW2→MASTER 1,093 s ; retour 0,000 s ; 10/10 réussis | Soutenue |
| E03 | Coupure d'alimentation : `virsh destroy fw1` (H1) | Interruption LAN / WAN 2,920 / 3,025 s médiane ; prise de relève FW2 3,066 s ; retour 0,000 s ; démarrage→MASTER 41,452 s ; 10/10 réussis | Soutenue |
| E04 | Ablation pfsync ON vs OFF (H2) | ON 5/5 : SSH 60/60 ticks + iperf3 terminé (150 077 440 o), FW2 10 états ; OFF 5/5 : les deux cassent, FW2 0 état ; la VIP bascule dans les deux cas | Soutenue (5/5 ON survivent, 5/5 OFF cassent) |
| E05 | Perte de lien LAN, WAN ou SYNC (H4) | LAN-down déplace les deux VIP (démotion FW1 240) ; WAN-down ne déplace que la VIP WAN (LAN reste sur FW1) ; SYNC-down fige la réplication, aucune VIP ne bouge | Partielle : soutenue pour LAN/SYNC, infirmée pour WAN-down |
| E06 | Bail Kea DHCP HA lors de l'extinction de FW1 (H6) | Bail témoin 0,575 s médiane ; bail en panne depuis FW2 62,253 s médiane (partner-down ≈60 s ; 21–24 sondes) | Soutenue (10/10) |
| E07 | Continuité du port-forward sur la VIP WAN (H7) | Interruption HTTP liée à la VIP 3,155 s médiane ; 21 succès + 1 échec pendant l'arrêt de FW1 (5/5) ; témoin IP physique 0 succès / 21 échecs | Soutenue (5/5 principal ; témoin négatif conforme) |
| E08 | Profils temporels CARP A / B / C (H8) | Interruptions médianes 2,817 / 5,207 / 3,336 s ; prise de relève 3,103 / 5,541 / 3,400 s ; battements 0,967 / 0,500 / 0,717 par s | Soutenue pour l'échelle A→B ; petit effet skew quantifié |

### 5.1 E01 — État stable de base et synchro d'alias XMLRPC

Hypothèse H0-baseline ; n=5 ; runs `20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`. Chaque run crée l'alias `LAB_E01` sur FW1, chronomètre son apparition sur FW2, puis le supprime.

- **Latence :** création 1,609 s médiane (IQR 0,010, min 1,592, max 1,740) ; suppression 1,509 s (IQR 0,113, min 1,439, max 1,611) — les dix opérations restent bien sous la limite protocolaire de 10 s.
- **Où se situe le délai :** dans r01, l'application PHP locale a rendu la main après 0,245 s et FW2 a affiché l'alias 1,365 s plus tard ; l'essentiel du délai est donc le chemin de synchronisation/application XMLRPC sur le secondaire.
- **Stabilité :** les rôles CARP (FW1 MASTER / FW2 BACKUP sur VHID1–2), les Creator IDs pfsync 1 et 2 et Kea sont restés sains ; 5/5 réussis, aucune anomalie.

> **Verdict — base satisfaite (5/5).** La synchronisation de configuration XMLRPC est assez rapide pour les opérations de maintenance ; chaque expérience ultérieure part de cet état stable.

![Figure 1](../figures/e01_sync_latency.png)

*Figure 1 — E01 : latence de création/suppression d'alias XMLRPC par run (n=5).*

### 5.2 E02 — Basculement planifié (mode maintenance)

Hypothèse H1 ; n=10 ; runs `20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10`. Le mode maintenance entre et sort sur FW1 ; les pings vers la VIP LAN sont à 0,2 s, avec des sondes de nouvelle connexion web et TCP/53 sur la VIP.

- **Disponibilité :** interruption ping 0,000 s au basculement et au retour dans chaque run (aucun ping perdu) ; les sondes web et TCP/53 sur la VIP n'ont aucun échec.
- **Plan de contrôle :** FW2→MASTER 1,093 s médiane (IQR 0,412, min 0,421, max 1,601) ; FW1 reprend MASTER en 1,389 s (IQR 1,335, min 0,532, max 2,034) ; rôles finaux valides 10/10.
- **Lire le zéro :** le zéro perte vaut à l'échantillonnage 0,2 s — aucun trou de plus d'un intervalle de ping n'a été observé ; les temps de rôle sont des temps de plan de contrôle depuis le déclenchement.

> **Verdict — H1 soutenue (10/10).** La maintenance planifiée est transparente pour le plan de données à la résolution de 0,2 s.

![Figure 2](../figures/e02_failover_outage.png)

*Figure 2 — E02 : interruption ping au basculement/retour et temps de transition CARP pour le basculement planifié (n=10).*

### 5.3 E03 — Basculement non planifié (coupure d'alimentation)

Hypothèse H1 ; n=10 ; runs `20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10`. Panne `virsh destroy fw1`, puis `virsh start fw1` ; pings à 0,2 s.

- **Interruption :** VIP LAN 2,920 s médiane (IQR 0,364, min 2,505, max 3,336) et VIP WAN 3,025 s (IQR 0,364, min 2,503, max 3,336), soit 12 à 16 pings perdus par direction ; le protocole accepte ≤5 s.
- **Prise de relève et retour :** FW2→MASTER 3,066 s médiane (IQR 0,475, min 2,722, max 3,449) ; le retour/préemption ne perd aucun ping (0,000 s, critère ≤3 s) et la demotion revient à 0 sur les deux nœuds ; aucun double-MASTER ; 10/10 réussis.
- **Pourquoi ce coût :** la coupure coûte ~3 s car le secours doit rater les annonces (advbase 1 s) avant de se promouvoir. Le démarrage→MASTER de FW1, 41,452 s médiane (IQR 1,977, 40,379–47,863), est du démarrage FreeBSD et des services, pas une interruption du plan de données : FW2 sert les VIP entre-temps.

> **Verdict — H1 soutenue (10/10).** La coupure d'alimentation coûte une vraie interruption d'environ 3 s ; au-delà, la VIP reste joignable en continu.

![Figure 3](../figures/e03_failover_outage.png)

*Figure 3 — E03 : interruption ping LAN/WAN et temporisation CARP pour le basculement par coupure (n=10).*

### 5.4 E04 — Ablation pfsync (basculement avec état)

Hypothèse H2 ; n=5 par cellule, 10 runs exécutés le 2026-12-18. Chaque run restaure son snapshot et passe la porte, puis lance une boucle SSH à un tick par seconde (60 ticks) et un flux TCP iperf3 de 60 s (`-t 60 -b 20M -J`) depuis `client` (10.10.20.100) via les VIP/NAT du pare-feu vers `lab-e04-server` (10.10.10.102) sur `lab-cloud`. FW1 est éteint en cours de session et maintenu éteint pour le reste du flux. ON utilise `services-ready` ; OFF utilise le snapshot dérivé `services-ready-pfsync-off` (pfsync désactivé, porte avec `STEADY_STATE_PFSYNC=off`). Le plafond de 20 Mbit/s protège l'hôte virtualisé ; ce n'est pas une propriété du lien.

- **ON — sessions survivantes (5/5).** SSH a terminé 60/60 ticks (sortie 0 ; trou maximal 4,327–4,390 s, médiane 4,385, IQR 0,035) ; iperf3 a terminé 5/5 (150 077 440 octets à chaque run ; 97–141 retransmissions, médiane 116).
- **ON — état présent sur FW2.** 10 états NAT/filtre correspondants avant la panne et 10 après le basculement.
- **ON — chronologie VIP.** Interruption LAN 2,712 s médiane (IQR 0,001, 2,712–3,336) ; prise de relève FW2 2,984 s médiane (IQR 0,059, 2,715–3,384). Runs `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`.
- **OFF — sessions cassées (5/5).** SSH est sorti 255 après 6 ticks ; iperf3 a été tué au timeout de 95 s (sortie −9, aucun octet ni JSON final).
- **OFF — aucun état sur FW2.** 0 état correspondant avant et après le basculement, alors que FW1 en détenait 10 avant d'être éteint.
- **OFF — chronologie VIP.** Interruption LAN 2,921 s médiane (IQR 0,414, 2,526–3,336) ; prise de relève FW2 3,066 s médiane (IQR 0,318, 2,826–3,595). Runs `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02` (plage chronologique ; ordre des répétitions r03–r05 puis r01–r02).

La VIP a basculé dans les deux cellules à un coût similaire, mais seule la paire avec pfsync a transporté l'état. En ON, FW2 détenait déjà les 10 états des flux serveur et les deux sessions ont continué au-delà d'un trou SSH d'environ 4,4 s avec des retransmissions iperf3 ; en OFF, FW2 n'avait aucun état pour le serveur et les deux sessions ont cassé.

> **Verdict — H2 soutenue (5/5 ON survivent ; 5/5 OFF cassent).** CARP déplace l'adresse, mais c'est pfsync qui permet au secours d'adopter les flux établis.

![Figure 4](../figures/e04_pfsync_ablation.png)

*Figure 4 — E04 : taux de survie SSH/iperf3 et nombre d'états correspondants sur FW2 avant/après l'extinction de FW1, pfsync ON vs OFF (n=5 par cellule).*

### 5.5 E05 — Localisation de panne (LAN / WAN / SYNC)

Hypothèse H4 ; n=5 par cellule, 15 runs. Chaque run coupe un lien de FW1 pendant 30 s puis le rétablit, tandis que des pings sondent les deux VIP pendant toute la durée.

- **LAN-down — motif 5/5 ; soutenue, avec anomalies post-récupération.** FW2 est devenu MASTER sur les deux VIP dans 5/5 runs et la demotion de FW1 a atteint 240 ; l'interruption de la VIP LAN est de 3,127 s médiane (IQR 0,623, min 2,711, max 3,336), les pings WAN restent continus et l'interruption de récupération LAN est de 0,000 s médiane (IQR 2,286, min 0, max 2,507 ; deux runs ont pris ~2,3–2,5 s). L'instantané final des rôles n'est valide que dans 2/5 runs : trois se terminent avec FW1 MASTER sur VHID2 alors que VHID1 est encore BACKUP (re-convergence transitoire), et dans r04 le `syncok` pfsync de FW1 est tombé à 0 après le retour du LAN sans se rétablir (>60 s ; paire restaurée depuis le snapshot avant le run suivant). Runs `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`.
- **WAN-down — H4 infirmée pour « toutes les VIP suivent ».** FW2 n'est devenu MASTER que pour WAN VHID2 ; FW1 est resté MASTER sur LAN VHID1 avec une demotion durable de 0. L'interruption de la VIP WAN est de 2,712 s médiane (IQR 0,417, min 2,503, max 3,128) ; les pings de la VIP LAN restent continus. Les cinq runs rapportent `hypothesis_pattern=false` / `passed=false` : mesures valides qui infirment H4. Les échantillons de log montrent une transition brève dans plusieurs runs : FW1 à demotion 240 avec VHID1 BACKUP, puis reprenant VHID1 en ~1 s. Runs `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`.
- **SYNC-down — réplication figée, aucune VIP ne bouge.** FW1 est resté MASTER et FW2 BACKUP sur les deux VHID pendant toute la coupure ; la demotion est restée à 0 et les deux flux de ping VIP n'ont rien perdu (motif 5/5, rôles finaux valides 5/5). Un alias `LAB_E05` créé sur FW1 pendant la coupure n'a atteint FW2 dans aucun run (0/5 dans la fenêtre de sondage de 5 s). Après le retour du lien, `syncok: 1` est vérifié sur les deux nœuds et la sauvegarde suivante de FW1 a propagé à FW2 l'alias manqué et un nouvel alias (sondage 1,25–1,36 s, 5/5) ; le nettoyage et la porte après nettoyage sont OK. Runs `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05`.

> **Verdict — H4 partiellement soutenue.** LAN-down et SYNC-down se comportent comme prévu ; WAN-down infirme « toutes les VIP suivent », et la récupération CARP/pfsync n'a pas toujours été propre.

![Figure 5](../figures/e05_link_loss.png)

*Figure 5 — E05 : interruption ping des VIP LAN/WAN pendant chaque cellule de perte de lien et après rétablissement (n=5 par cellule).*

### 5.6 E06 — Basculement DHCP Kea HA

Hypothèse H6 ; n=5 par cellule, 10 runs. Une macvlan temporaire dans le conteneur client, avec une MAC de sonde fixe, demande un bail via busybox udhcpc (une tentative par essai, sans DHCPRELEASE) : d'abord avec FW1 allumé, puis avec FW1 détruit (`virsh destroy`) et redémarré après l'obtention du bail.

- **Contrôle — FW1 allumé (5/5).** Chaque sonde a reçu `10.10.20.150` du server-id `10.10.20.252` (FW1) avec passerelle et DNS `10.10.20.254` (VIP LAN) ; le temps de bail est de 0,575 s médiane (IQR 0,029, min 0,571, max 1,177). Le même bail actif (adresse, MAC, expiration) est visible sur les deux nœuds, aucune adresse ni MAC active n'est dupliquée, les sessions HA de Kea sont en ligne et 5/5 runs réussissent. Runs `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`.
- **Panne — FW1 éteint (5/5).** FW2 a repris CARP en 2,706–3,129 s ; Kea est resté actif sur FW2 avec la session pair absente (`ha_peer_session=none` tant que FW1 est injoignable). Les sondes répétées à tentative unique (21–24 tentatives) ont échoué jusqu'à ce que FW2 accorde `10.10.20.150` avec le server-id `10.10.20.253` et la passerelle/DNS VIP ; le temps entre l'extinction et le bail est de 62,253 s médiane (IQR 1,231, min 61,058, max 63,092), cohérent avec le `max-response-delay` configuré à 60 s : la fenêtre partner-down, pas CARP, domine. Le bail est visible sur FW2 pendant la panne ; après redémarrage de FW1, le même bail actif (même expiration) est présent sur les deux nœuds sans doublon, les sessions pair sont de nouveau en ligne et 5/5 runs réussissent. Runs `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`.

> **Verdict — H6 soutenue (10/10).** Un client DHCP obtient quand même un bail valide avec les options VIP depuis FW2, au prix d'attendre la fenêtre partner-down.

![Figure 6](../figures/e06_dhcp_failover.png)

*Figure 6 — E06 : temps de bail DHCP et tentatives de sonde, FW1 allumé vs éteint (n=5 par cellule).*

### 5.7 E07 — Continuité du port-forward sur la VIP WAN

Hypothèse H7 ; 7 runs (5 principaux + 2 témoins négatifs). Une redirection de port WAN TCP 8080 vers web `10.10.20.10:80` est échantillonnée par `curl` depuis `cloud-tester` à ~1/s ; chaque réponse doit renvoyer la page marqueur.

- **Principal — règle liée à la VIP (5/5).** La règle est liée à la VIP CARP WAN `10.10.10.254:8080` ; la page marqueur est renvoyée avec un seul hash de marqueur par run. Après extinction de FW1, FW2 devient MASTER en 2,665–3,041 s et la fenêtre d'interruption HTTP est de 3,155 s médiane (IQR 0,038, min 3,078, max 3,227). Un seul échantillon échoue par run tandis que 21 requêtes réussissent pendant l'arrêt de FW1 ; la queue après retour est propre sur 20 s et 5/5 runs réussissent. Runs `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`.
- **Témoin négatif — IP WAN physique (r07, supplante r06).** La même redirection est liée à l'adresse WAN physique de FW1 `10.10.10.11:8080`, à partir du snapshot documenté `services-ready-e07` avec des boucles curl parallèles à 1 req/s (`20261217T182812Z-e07-r07`). L'URL sur l'IP physique répond avec le marqueur avant la panne (4 succès de base ; intervalle de base médian et max 1,0 s), puis cumule 0 succès / 21 échecs pendant l'arrêt de FW1, avec une queue propre après redémarrage ; l'URL VIP ne répond jamais (0 succès de base), comme attendu tant que la règle est liée à l'IP physique. Le run passe comme témoin négatif : une liaison à l'IP WAN physique ne suit pas le basculement. r06 (`20261217T173216Z-e07-r06`) reste inchangé dans le jeu de preuves mais est supplanté par r07 (lignée de snapshot documentée, cadence de 1 s) ; ce n'est pas la preuve négative finale.

> **Verdict — H7 soutenue (5/5 + témoin négatif).** Le service lié à la VIP survit au basculement avec une interruption d'environ 3 s résolue à l'échantillonnage curl d'environ 1 s ; une liaison sur l'IP physique ne suit pas.

![Figure 7](../figures/e07_wan_vip_forward.png)

*Figure 7 — E07 : interruption HTTP de la VIP WAN au basculement (principal) et succès/échecs du témoin négatif sur l'URL physique pendant l'arrêt de FW1.*

### 5.8 E08 — Sensibilité à la temporisation CARP (profils A/B/C)

Hypothèse H8 ; 25 runs (A n=10, B n=10, C n=5) ; panne `virsh destroy fw1` comme en E03, pings à 0,2 s, chaque profil restauré depuis son snapshot dérivé vérifié au démarrage `services-ready-timingA/B/C` (§3.2). Le profil A est la référence (advbase 1, skew FW1 1 / FW2 101), B double advbase (2 ; skew 1/101), et C garde advbase 1 mais augmente le skew (FW1 100 / FW2 200). Runs : A `20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10` ; B `20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10` ; C `20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05`.

| Profil | advbase ; skew FW1/FW2 | n | Interruption : médiane (IQR ; min–max) | Prise de relève FW2 : médiane (min–max) | Annonces au repos ; basculements de rôle |
|---|---:|---:|---|---|---:|
| A | 1 ; 1/101 | 10 | 2,817 s (0,416 ; 2,504–3,336) | 3,103 s (3,009–3,503) | 0,967/s (58/60 s) ; 0 |
| B | 2 ; 1/101 | 10 | 5,207 s (0,394 ; 4,375–5,832) | 5,541 s (4,735–6,072) | 0,500/s (30/60 s) ; 0 |
| C | 1 ; 100/200 | 5 | 3,336 s (0,207 ; 3,128–3,752) | 3,400 s (3,046–3,723) | 0,717/s (43/60 s) ; 0 |

L'interruption au retour est de 0,000 s sur tous les runs (10/10, 10/10, 5/5) et les 25 runs réussissent avec des rôles finaux valides.

- **Échelle A→B (advbase double).** L'interruption médiane passe de 2,817 s → 5,207 s (ratio 1,85 ; +2,39 s) et la prise de relève de 3,103 s → 5,541 s (+2,44 s), tandis que la cadence des annonces tombe de 0,967/s → 0,500/s (ratio 0,517 ; nominalement la moitié, l'écart à 0,500 venant de la frontière de capture de 60 s).
- **Skew C vs A.** Le profil C augmente l'interruption de +0,52 s et la prise de relève de +0,30 s (~10 %) ; les annonces du primaire sont espacées de 1,399 s (prio 100 ; 0,717/s), soit advbase 1 + 100/256 ≈ 1,391 s contre ≈1,0 s en A. Le skew retarde donc la détection par le secours de façon mesurable, mais bien moins que le doublement d'advbase.
- **Contexte.** Les médianes démarrage→MASTER de FW1 (48,527 / 48,761 / 46,157 s pour A/B/C) sont dominées par le redémarrage, pas par le réglage temporel ; la cadence des annonces provient d'une seule capture au repos de 60 s par profil ; aucun basculement de rôle n'a été vu dans ses 60 sondages d'une seconde.

> **Verdict — H8 soutenue avec nuance.** L'échelle d'advbase et la division des battements sont confirmées ; le skew ajoute une pénalité de détection petite mais réelle ; la préemption n'a pas été manipulée séparément.

![Figure 8](../figures/e08_carp_timing.png)

*Figure 8 — E08 : interruption au basculement/retour par profil CARP et cadence des battements au repos (A/B n=10, C n=5).*

## 6. Discussion

Cette section interprète les valeurs mesurées ; tous les chiffres proviennent de la section 5.

### 6.1 Basculement planifié vs non planifié (E02 vs E03)

**Plan des données.** Le basculement planifié devrait être au moins aussi rapide et plus déterministe que la coupure : le mode maintenance rétrograde FW1 immédiatement, alors qu'une coupure doit attendre la perte des annonces. E02 ne perd aucun ping, alors qu'E03 laisse la VIP injoignable une médiane de 2,920 s (LAN) / 3,025 s (WAN).

**Plan de contrôle et retour.** La prise de relève par FW2 est plus rapide après maintenance (médiane 1,093 s) qu'après coupure (3,066 s), avec une dispersion voisine (IQR 0,412 vs 0,475 s). Le chemin de retour diffère structurellement : en maintenance, FW1 reprend MASTER en une médiane de 1,389 s (IQR 1,335 s), tandis qu'après un cycle d'alimentation l'interruption ping au retour est nulle mais FW1 a besoin d'une médiane de 41,452 s rien que pour redémarrer jusqu'à MASTER. E02 est donc plus rapide à la prise de relève ; les ~41 s d'E03 sont le coût du redémarrage, pas une interruption du plan de données, car la VIP reste joignable via FW2.

**Cohérence avec E08.** Le profil A applique la même panne d'extinction sous la temporisation de référence et reproduit ce tableau (interruption médiane 2,817 s, prise de relève 3,103 s ; §5.8), tandis que le profil B montre que doubler advbase double à peu près le coût de détection.

### 6.2 Ce que pfsync apporte réellement (E04)

**CARP seul ne déplace que l'adresse.** H2 prédit que sans pfsync une session établie casse même si CARP bascule toujours. E04 mesure exactement ce partage : la VIP LAN a basculé dans les deux cellules à un coût similaire (interruption médiane ~2,7–3,1 s, prise de relève ~3 s), mais seule la paire avec pfsync a transporté l'état.

**pfsync transporte l'état — à un coût.** Avec pfsync ON, FW2 conservait les mêmes 10 états NAT/filtre du serveur avant et après l'extinction de FW1, la boucle SSH a continué (60/60 ticks) au-delà d'un trou d'environ 4,4 s et le flux iperf3 s'est achevé avec 97–141 retransmissions. Avec pfsync OFF, FW2 n'avait aucun état correspondant, et la session SSH (sortie 255 après 6 ticks) comme le flux iperf3 (tué au timeout de 95 s, sans JSON final) ont cassé. La survie des sessions n'est donc pas gratuite avec CARP : c'est pfsync qui permet au secours d'adopter les flux établis, et les retransmissions montrent le coût même quand il le fait. L'interruption ON d'E04 est cohérente avec celle d'E03 en cas de coupure.

### 6.3 Localisation de panne (E05)

**LAN-down et SYNC-down se comportent comme prévu.** H4 attend qu'une perte LAN ou WAN rétrograde FW1 pour déplacer toutes les VIP, et qu'une perte SYNC laisse les VIP en place tout en figeant la réplication. LAN-down confirme le premier motif (FW2 MASTER sur les deux VIP 5/5, demotion FW1 240). SYNC-down confirme la moitié « secours obsolète » : aucune VIP n'a bougé et la demotion est restée à 0, alors qu'un alias créé sur FW1 n'a jamais atteint FW2 pendant la coupure ; après le retour du lien, la sauvegarde FW1 suivante a propagé l'alias manqué et un nouveau, donc l'obsolescence ne se résorbe qu'à la prochaine écriture de configuration.

**WAN-down sépare l'hypothèse.** Seule WAN VHID2 a bougé ; FW1 a gardé LAN VHID1 avec une demotion durable de 0 après un transitoire d'environ 1 s à demotion 240. Cela infirme la moitié « toutes les VIP suivent » de H4 pour la perte WAN.

**La récupération n'est pas toujours propre.** Le comportement CARP/pfsync après récupération n'a pas toujours été propre (voir §5.5 et §7).

### 6.4 Économie du réglage temporel (E08)

**advbase fait évoluer l'interruption et les annonces comme prévu.** H8 prédit que l'interruption croît avec advbase et que la cadence des battements diminue de moitié du profil A au profil B. Doubler advbase de 1 à 2 a porté l'interruption médiane de 2,817 s à 5,207 s (×1,85 ; +2,39 s) et la prise de relève de FW2 de 3,103 s à 5,541 s, tandis que la cadence d'annonces mesurée tombait de 0,967/s à 0,500/s (ratio 0,517 ; nominalement la moitié, l'écart venant de la frontière de capture de 60 s).

**Le skew est un levier plus petit mais mesurable.** Le profil C (advbase 1, skew FW1 100 / FW2 200) montre un espacement d'annonces de 1,399 s sur le primaire (advbase 1 + 100/256 ≈ 1,391 s) et une prise de relève médiane de 3,400 s, soit +0,30 s (~10 %) par rapport à A avec +0,52 s d'interruption. Le skew du primaire retarde donc mesurablement la détection par le secours, parce qu'il allonge la période d'annonce du primaire, mais l'effet reste petit devant celui d'advbase (~+2,44 s de prise de relève pour B).

**Ce qui reste non mesuré.** La préemption elle-même n'a pas été manipulée séparément (FW1 revenait toujours après redémarrage), donc la moitié « préemption » de H8 reste non mesurée.

## 7. Limites et validité

Les résultats valent à l'intérieur de l'enveloppe de validité suivante. Chaque limite est, lorsque c'est possible, associée à la mitigation déjà intégrée au protocole.

### 7.1 Validité interne, externe et de construit

- **Validité interne :** un seul hôte KVM, temporisation virtuelle, petits échantillons (n=5/10), granularité de ping de 0,2 s et pannes déclenchées par l'opérateur. Mitigations : porte d'état stable, protocole pré-enregistré, remise à snapshot et rapport de distributions.
- **Validité externe :** ponts KVM/libvirt plutôt que VirtualBox, satellites conteneurisés plutôt que VM Windows/AD/Elastic (écarts acceptés D1/D2), double NAT sur le chemin WAN et absence de switch physique, de FAI ou de coupure réelle. Les conclusions valent pour cette topologie et ce couple de versions.
- **Validité de construit :** le ping vers la VIP LAN mesure l'accessibilité, pas le succès applicatif ; E04 ne mesure la persistance d'état qu'à travers une session SSH et un flux iperf3 via un seul serveur, donc elle montre que l'état a survécu, pas que toute application l'aurait fait.

### 7.2 Limites de l'ablation E04

Un seul serveur (`lab-e04-server`, 10.10.10.102) et une seule paire SSH + iperf3 par run ; le plafond iperf3 de 20 Mbit/s est une adaptation pour protéger l'hôte virtualisé, pas une propriété du lien ; l'échec iperf3 en OFF est classé par le timeout/kill de 95 s sans JSON final, et la casse SSH par code de sortie/timeout ; la table d'états est filtrée sur l'IP du serveur et échantillonnée seulement avant et après basculement ; FW1 est resté éteint pour le reste du flux, donc le coût du redémarrage n'entre pas en jeu ; n=5 par cellule. Les runs ON retransmettent encore 97–141 segments, donc la survie n'est pas sans perte.

### 7.3 Résolution d'échantillonnage et couverture

- **Résolution :** des pings à 0,2 s ne voient pas les trous infra-intervalle ; le zéro perte d'E02 est donc une borne supérieure (<0,2 s), pas la preuve d'une interruption de durée nulle ; les chronologies de rôle mêlent des transitions du logger à 1 s et des sondages d'état périodiques, et les rôles finaux sont un seul instantané, si bien que les transitions brèves (p. ex. la rétrogradation/reprise VHID1 en WAN-down) n'apparaissent que sur des échantillons isolés ; E07 échantillonne le HTTP à ~1 s (le témoin négatif r07 utilise des boucles parallèles à 1 req/s avec un intervalle de base médian/max de 1,0 s), si bien que sa fenêtre d'interruption est résolue à environ une seconde ; E06 observe l'attente partner-down de Kea par des tentatives DHCP discrètes, donc l'instant où Kea devient prêt est encadré par les tentatives.
- **Couverture des métriques secondaires :** la cadence des battements d'E08 provient d'une seule capture au repos de 60 s par profil (n=1), et son contrôle des basculements de rôle ne couvre que 60 sondages d'une seconde dans cette fenêtre.

### 7.4 Anomalies et témoins négatifs

- **Anomalies après récupération :** dans LAN-down r04, le `syncok` pfsync de FW1 est resté à 0 après le retour du lien (persisté >60 s ; la paire a été restaurée depuis le snapshot avant le run suivant), et l'instantané de rôles final n'était valide que dans 2/5 runs LAN-down car CARP re-convergeait encore. La récupération ne se fait donc pas toujours seule dans la fenêtre du run.
- **Attente infirmée :** WAN-down n'a pas déplacé la VIP LAN (demotion durable 0) ; la moitié « toutes les VIP suivent en cas de perte LAN ou WAN » de H4 ne vaut que pour la perte LAN ; la VIP WAN a bien bougé (interruption médiane 2,712 s).
- **Témoin négatif (E07) :** avec la redirection liée à l'IP WAN physique de FW1 (r07, supplantant r06), le service web n'était joignable que tant que FW1 était allumé (4 succès de base, puis 0 succès / 21 échecs pendant l'arrêt de FW1), et l'URL VIP ne répondait jamais ; le témoin contraste les choix de liaison, pas une interruption de la VIP sous une règle fonctionnelle. r06 est conservé inchangé mais supplanté.
- **Profils de temporisation (E08) :** chaque profil utilise une seule lignée de snapshot et une seule capture au repos de 60 s ; le ratio de battements B/A (0,517) est une estimation ponctuelle, l'effet du skew (+0,30 s de prise de relève) n'est mesuré que sur un seul couple de skew (100/200), et les runs subissent la gigue temporelle du même hôte virtuel.

## 8. Conclusion

Le cluster à deux nœuds répond à la question de recherche dans les limites du §7. À l'échantillonnage de 0,2 s, le basculement planifié a été transparent, et la coupure d'alimentation a coûté une interruption LAN médiane de 2,920 s avec FW2 prenant la relève en 3,066 s (E03). Récapitulatif des hypothèses :

- **H1 — soutenue.** E02 n'a perdu aucun ping à l'échantillonnage 0,2 s ; E03 a coûté une interruption médiane de 2,920 s (LAN) / 3,025 s (WAN), FW2 prenant la relève en 3,066 s.
- **H2 — soutenue.** Avec pfsync ON, les deux sessions ont survécu à l'extinction de FW1 dans 5/5 runs (FW2 conservant 10 états correspondants), tandis qu'avec pfsync OFF les deux ont cassé dans 5/5 runs (0 état) même si la VIP basculait toujours (E04, réintégrée et exécutée le 2026-12-18).
- **H3 — partiellement étayée.** Le port-forward sur la VIP WAN a survécu au basculement alors qu'une liaison à l'IP physique non (E07), et le NAT sortant traduit vers la VIP WAN (§4.2, G6), mais le contraste du NAT sortant après basculement n'a pas été mesuré directement.
- **H4 — partagée.** La perte LAN a déplacé les deux VIP et la perte SYNC a figé la réplication, mais la perte WAN a laissé la VIP LAN sur FW1, infirmant « toutes les VIP suivent » (E05).
- **H6 — soutenue.** Un client DHCP a obtenu un bail valide avec les options VIP de FW2 après la fenêtre partner-down d'environ 60 s de Kea (E06).
- **H7 — soutenue.** Le port-forward lié à la VIP a survécu au basculement et le témoin négatif sur l'IP physique a échoué comme prévu (E07).
- **H8 — soutenue avec nuance.** L'échelle d'advbase et la division des battements sont confirmées, avec une petite pénalité de skew mesurable ; la préemption n'a pas été mesurée séparément (E08).
- **Reproductibilité — complète.** La paire tourne en CE 2.9.2 avec CARP, pfsync, XMLRPC et Kea HA ; le harnais impose l'état stable et des preuves append-only.

## Annexes

A. Extraits de procédures · B. Inventaire des versions · C. Hashes des artefacts et index des run-ids (SHA-256) · D. Glossaire (FR/EN)

### A. Extraits de procédures

- **Commandes** (collecte, snapshots, pannes) : `docs/fr/runbooks/harness.md`, `snapshot-restore.md` et `failover.md`.
- **Script/storyboard de la vidéo (3 min) :** `docs/fr/runbooks/video-script.md`.

### B. Inventaire des versions

- **Logiciels :** pfSense CE 2.9.2-RELEASE / FreeBSD 16.0-CURRENT ; Kea DHCPv4 HA ; Unbound ; libvirt 10.0.0 ; Ubuntu 24.04.5 ; Docker 29.10.1 ; ansible-core 2.22.1 ; pfsensible.core 0.8.0.
- **Domaines FW1/FW2** (`infra/kvm/domain-fw1.xml`, `infra/kvm/domain-fw2.xml`) : 1 vCPU, 2048 MiB de RAM, trois NIC virtio dans l'ordre WAN/LAN/SYNC et un disque qcow2 virtuel de 12 Gio (1,69 Gio alloués ; `docs/fr/00-host-inventory.md`). E04 utilise en plus le conteneur optionnel `lab-e04-server` à `10.10.10.102` sur `lab-cloud` (point de terminaison SSH + iperf3 ; `harness/e04-server.sh`).

### C. Hashes des artefacts et index des run-ids (SHA-256)

Les hashes des artefacts par run sont dans `results/raw/<run-id>/metadata.json` ; les hashes de configuration des nœuds y sont aussi et dans le journal de construction `docs/fr/03-build-log.md`, jamais le contenu de `config.xml`. Le tableau ci-dessous est l'index des run-ids référencé par la section 5.

| Exp. | Runs | Plages de run-ids |
|---|---:|---|
| E01 | 5 | `20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05` |
| E02 | 10 | `20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10` |
| E03 | 10 | `20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10` |
| E04 | 10 | ON `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05` ; OFF `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02` |
| E05 | 15 | LAN `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05` ; WAN `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05` ; SYNC `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05` |
| E06 | 10 | Contrôle `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05` ; panne `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05` |
| E07 | 7 | Principal `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05` ; négatifs `20261217T173216Z-e07-r06` (supplanté) et `20261217T182812Z-e07-r07` |
| E08 | 25 | A `20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10` ; B `20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10` ; C `20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05` |

### D. Glossaire (FR/EN)

Voir `docs/fr/glossary.md` / `docs/en/glossary.md` : basculement = failover, adresse IP virtuelle = Virtual IP, table d'états = state table, cerveau coupé en deux = split-brain, état stable = steady state.
