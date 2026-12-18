# 05 — Plan de remédiation (passe de vérité, 2026-12-15)

Statut : **plan de référence courant** pour combler l'écart entre la
conception écrite et le laboratoire tel qu'il existe réellement sur l'hôte.
Épopée : **#1**. Passe de vérité documentaire : **#2**. Règles de preuve pour
chaque run revendiqué au titre de ce plan :
[`docs/fr/06-evidence-policy.md`](06-evidence-policy.md).
**M0, M1 et M2 sont terminés (M0/M1 le 2026-12-15 ; M2 vérifié le
2026-12-16 ; #13/#14 vérifiés) ; M3 est terminé et vérifié : #15 (G3–G5,
snapshot `ha-working`, 2026-12-16), #17 (conteneurs aux IP fixes, matrice de
connectivité 26/26 PASS, règle ping VIP WAN synchronisée, 2026-12-17) et #16
(paire mise à niveau vers CE 2.9.2, Kea DHCP HA, DNS via VIP LAN, NAT sortant
vers la VIP WAN, snapshot `services-ready`, 2026-12-17).** La persistance
après redémarrage de l'hôte a été vérifiée le 2026-12-16 ; la joignabilité
des conteneurs G1 et les services G6 ont été vérifiés le 2026-12-17
(`check-connectivity.sh` 26/26 PASS ; bail DHCP et DNS via VIP). Le harnais
M4 (#18) est implémenté et vérifié en réel le 2026-12-17 ; les expériences
E01–E08 sont prouvées (2026-12-17 ; E04 dé-scopée le 2026-12-17 puis
rétablie/vérifiée le 2026-12-18), donc M4 est terminé et seul M5 (#27
rapport, vidéo et signature) reste.

> Jumeau anglais : [`docs/en/05-remediation-plan.md`](../en/05-remediation-plan.md)

## 1. Résumé du verdict courant

- **Conception : solide et complète.** Le protocole de recherche, le plan
  d'adressage, la matrice d'équivalence, les protocoles expérimentaux E01–E08,
  les procédures, le squelette du rapport et la structure bilingue
  (`docs/fr/01-research-protocol.md`, `docs/fr/02-address-plan.md`,
  `docs/fr/04-equivalence-matrix.md`, `experiments/`) sont en place et
  cohérents entre eux.
- **Implémentation : M0 et M1 terminés (2026-12-15), et non plus en Phase 0.**
  Le 2026-12-15, l'hôte disposait de KVM/libvirt, Docker et Ansible
  installés ; l'installation unattended de pfSense CE 2.7.2 était résolue ;
  FW1 et FW2 avaient leurs configurations de base installées sur leurs
  disques (`/var/lib/libvirt/images/pfsense-ha-fw1.qcow2`,
  `pfsense-ha-fw2.qcow2`). M1 a ensuite livré le réseau hôte persistant
  (profils NetworkManager `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` +
  `lab-lan-shim`/`lab-cloud-shim`, tous en autoconnect ; sysctl
  `net.ipv4.ip_forward=1` dans `/etc/sysctl.d/99-pfsense-ha-lab.conf`), les
  scripts de provisioning commités sous `infra/kvm/provision/`, et le
  bootstrap root sans argument à périmètre limité
  `infra/kvm/root-bootstrap.sh` exécuté avec succès via
  `/etc/sudoers.d/90-pfsense-ha-lab` (chemin exact du script seul ; aucun
  `NOPASSWD:ALL`, aucun `pkexec`). La séquence golden a réussi : `verify`
  10 PASS / 0 FAIL / 0 SKIP, sauvegardes de configuration exportées hors du
  dépôt vers
  `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z`
  (0700/0600, `SHA256SUMS` vérifié), et les snapshots golden `fw1-clean`,
  `fw2-clean` et `fw-clean` existent sur les deux domaines. Les deux VM ont
  été laissées à l'arrêt.
- **La perte éphémère antérieure est désormais historique.** Après le
  redémarrage de l'hôte du 2026-12-15, les ponts/shims/NAT d'avant M1 et les
  auxiliaires de `/tmp` avaient été perdus ; M1 les a remplacés par les
  profils persistés ci-dessus. Avec les VM à l'arrêt, les ponts sont en
  `DOWN`/`NO-CARRIER` et les shims en `LOWERLAYERDOWN` (aucune `inet` tant
  qu'une VM ne fournit pas de porteuse, puis reconnexion automatique —
  vérifié en conditions réelles avec un démarrage test de fw1). Le NAT hôte
  est désormais présent et persistant (M2/#13 vérifié le 2026-12-16,
  revérifié le 2026-12-17 après #108 : SNAT iptables-nft explicite vers
  l'IPv4 du lien montant avec appels bridge-netfilter désactivés,
  `pfsense-ha-lab-nat.service`), et les conteneurs satellites sont déployés
  (M3/#17 vérifié le 2026-12-17 : six conteneurs épinglés par digest aux IP
  fixes, matrice de connectivité 26/26 PASS). Un test en conditions réelles
  de persistance après redémarrage de l'hôte a été exécuté le 2026-12-16 :
  profils/shims, `ip_forward` et le service NAT sont remontés
  automatiquement ; la joignabilité des conteneurs sur LAN/cloud est
  vérifiée par `check-connectivity.sh` (26/26 PASS ; le bail DHCP et le DNS
  via VIP #16 ont été vérifiés le 2026-12-17 sur la paire CE 2.9.2 mise à
  niveau). Voir les
  faits vérifiés dans
  [`docs/fr/00-host-inventory.md`](00-host-inventory.md).
- **Des preuves expérimentales existent désormais (M4, 2026-12-17/18).**
  `results/raw/` contient des runs complets pour E01–E08
  (analyseur : E01 n=5, E02 n=10, E03 n=10, E04 n=10 (5 par cellule pfsync),
  E05 n=15, E06 n=10, E07 n=7 avec r06 remplacé par r07, E08 n=25 sur les
  profils A/B/C) ; la cellule WAN de E05 réfute valablement H4 (voir #23), et
  E04 (#22) a été dé-scopée le 2026-12-17 puis rétablie à la demande de
  l'utilisateur et vérifiée le 2026-12-18 (H2 soutenue : pfsync activé a
  survécu 5/5, désactivé a cassé 5/5). La vérification golden de M1 et les
  contrôles en conditions réelles de M3 sont des vérifications de
  construction, pas des preuves expérimentales ; les runs M4 ci-dessus le
  sont.
- **Dépôt et documentation étaient périmés.** Les README indiquaient encore
  « squelette Phase 0 uniquement, aucune image… », et l'inventaire de l'hôte
  décrivait encore les valeurs préliminaires du 2026-12-12 (13 Go libres,
  `virsh`/`ansible` absents) qui ne tenaient plus le 2026-12-15. Le présent
  plan, #2, en était la correction, et le statut M1 ci-dessus remplace son
  cadrage d'avant M1.
- **Les contraintes fortes ont changé.** Le disque (et la RAM) ne sont plus
  les ressources rares (voir l'inventaire). M0–M3 sont terminés et vérifiés
  (M3 achevé le 2026-12-17 avec #16), y compris la paire CE 2.9.2, Kea DHCP
  HA, le DNS et le NAT vers la VIP WAN (`services-ready`). Le harnais M4
  (#18) est implémenté et vérifié en réel le 2026-12-17 ; E01–E08 sont
  prouvées (E04 rétablie le 2026-12-18), M4 est terminé, et M5 (#27) reste.

## 2. Principes de remédiation

1. **Corriger d'abord les causes racines.** La persistance et l'état golden
   (M1, terminé), le NAT cloud (M2) et la HA (M3) sont corrigés avant que toute
   expérience soit présentée comme preuve — le séquençage est au §4.
2. **Tout ce qui persiste vit dans le dépôt.** Les définitions réseau de
   l'hôte, les scripts de provisioning, le XML des domaines, les règles
   nftables/Docker et les procédures sont versionnés ; les scripts auxiliaires
   de `/tmp` et l'historique de shell ponctuel ne sont pas un système de
   construction. Ce qui n'est pas dans le dépôt ne survit pas à un
   redémarrage et ne peut pas être relu.
3. **Bootstrap root unique et relu — livré en M1 (#12).** La configuration
   privilégiée de l'hôte passe par **une seule** voie root relue, idempotente
   et sans argument (`infra/kvm/root-bootstrap.sh`) autorisée uniquement via
   le drop-in `sudoers` à périmètre limité `/etc/sudoers.d/90-pfsense-ha-lab`
   pour ce script exact (aucun `NOPASSWD:ALL`, aucun dialogue `pkexec`). Elle
   a été exécutée avec succès ; la réexécution est idempotente.
4. **Snapshots avant chaque expérience.** Restaurer un snapshot nommé
   golden/`ha-working` avant chaque run (règle 2 du protocole) ; ne jamais
   expérimenter sur la seule copie d'un état connu bon.
5. **Schéma de preuve append-only.** Preuves brutes par run dans
   `results/raw/<run-id>/` avec `metadata.json` (heure UTC, versions, SHA-256
   de la configuration, nom du snapshot, commit git) ; les corrections sont de
   nouveaux run-ids, jamais des éditions. Contrat :
   [`docs/fr/06-evidence-policy.md`](06-evidence-policy.md) (#5).
6. **Flux piloté par les issues, PR uniquement, avec CI requise.** Le travail
   est suivi dans les issues GitHub (#1–#27), n'arrive que par pull requests —
   `main` est protégée — et doit passer les contrôles requis (`make check`
   en local ; CI selon #4), l'approbation CodeRabbit (ou une dérogation
   humaine documentée selon
   [`docs/fr/07-coderabbit.md`](07-coderabbit.md)) et une approbation avant
   fusion. Aucun push direct sur `main`. Les détails CodeRabbit vivent
   dans [`docs/fr/07-coderabbit.md`](07-coderabbit.md) / `CONTRIBUTING.fr.md`.
7. **Aucun résultat fabriqué.** Une affirmation sans preuve liée (logs/pcaps/
   `metadata.json` sous `results/raw/`) est un plan ou une hypothèse, pas un
   résultat. Les énoncés périmés sont corrigés ou datés, jamais conservés en
   silence.
8. **Jumeaux EN/FR.** Chaque document orienté humain de ce plan existe en
   anglais et en français avec la même structure ; `make check-i18n` vérifie
   l'appariement.

## 3. Plan phasé M0–M5

Clé de priorité : **P0** = bloque le jalon suivant ou toute revendication
expérimentale ; **P1** = requis pour clore son jalon ; **P2** =
objectif bonus/facultatif sauf requalification explicite (§6).

### M0 — Hygiène du dépôt et CI — **terminé le 2026-12-15**

| Issue | Priorité | Travail |
|---|---|---|
| #1 | P0 | Épopée : remédiation/reprise du labo (issue de suivi M0–M5) |
| #2 | P0 | Passe de vérité documentaire : le présent plan + inventaire hôte vérifié + statut des README (ce travail) |
| #3 | P0 | Flux/modèles/protection de branche : modèles d'issue et de PR, docs `CONTRIBUTING`, `main` protégée (PR uniquement) |
| #4 | P0 | CI forte : contrôles requis sur chaque PR (au minimum `make check` — appariement i18n + sanité XML), en refus par défaut |
| #5 | P0 | Contrat de preuve : `docs/fr/06-evidence-policy.md` (+ jumeau EN) définissant le schéma append-only |
| #7 | P1 | Trace de l'installation unattended : installation pfSense CE 2.7.2 telle que construite (fichier de réponses/preseed, provenance ISO/ISO diag, hashes) afin de reconstruire FW1/FW2 au lieu de s'en souvenir |
| #8 | P1 | Dérive configuration/documentation : audit du XML des domaines, du compose, des scripts, des procédures et des docs face à l'hôte/aux VM tels qu'ils sont ; corriger ou dater chaque divergence |

### M1 — Persistance hôte et état golden — **implémenté et vérifié en conditions réelles le 2026-12-15 ; #9–#12 clos**

| Issue | Priorité | Travail |
|---|---|---|
| #9 | P0 | Réseau hôte persistant et idempotent : `br-lan`/`br-cloud`/`br-sync` + `lan-shim`/`cloud-shim` définis dans une configuration versionnée (NetworkManager, selon l'inventaire/le runbook), appliqués de façon idempotente — **clos le 2026-12-15** : profils `lab-br-lan`/`lab-br-sync`/`lab-br-cloud`/`lab-lan-shim`/`lab-cloud-shim` persistés avec `autoconnect=yes`, STP/multicast snooping désactivés, sysctl `ip_forward=1` persisté ; persistance après redémarrage vérifiée le 2026-12-16 (voir preuves M2), joignabilité des conteneurs toujours en attente, donc la preuve complète de G1 n'est pas revendiquée |
| #10 | P0 | Restaurer VM/sauvegardes et prendre les snapshots golden : faire repartir FW1/FW2 avec leurs configurations de base (ou reconstruire selon #7), vérifier, puis snapshoter `fw1-clean`, `fw2-clean` et le combiné `fw-clean` — **clos le 2026-12-15** : `verify` golden 10 PASS / 0 FAIL / 0 SKIP, sauvegardes de configuration exportées hors du dépôt (`…/backups/20261215T102415Z`, `SHA256SUMS` vérifié), snapshots `fw1-clean`/`fw2-clean`/`fw-clean` sur les deux domaines, VM laissées à l'arrêt |
| #11 | P0 | Scripts de provisioning dans le dépôt : chaque étape affectant l'hôte/les VM de la session éphémère perdue recréée en scripts relus dans `infra/` (contrôle seul par défaut, application explicite), rien n'est reconstruit uniquement dans `/tmp` — **clos/livré le 2026-12-15** : scripts commités sous `infra/kvm/provision/` |
| #12 | P0 | Voie bootstrap root unique et relue : un seul point d'entrée root audité (périmètre sans mot de passe ou lancé par l'opérateur, selon la décision §6) remplaçant les dialogues `pkexec` graphiques répétés — **clos/livré et exécuté le 2026-12-15** : `infra/kvm/root-bootstrap.sh` unique et sans argument sous le `sudoers` à périmètre limité `/etc/sudoers.d/90-pfsense-ha-lab` (chemin exact seul, aucun `NOPASSWD:ALL`, aucun `pkexec`) ; paquets manquants installés, réexécution idempotente |

### M2 — Connectivité cloud et outillage — **terminé et vérifié le 2026-12-16 ; #13/#14 vérifiés**

| Issue | Priorité | Travail |
|---|---|---|
| #13 | P0* | Diagnostic et correction du chemin NAT/Internet : étudier la sémantique d'abandon `FORWARD` de Docker/libvirt (chaîne `DOCKER-USER`), les symptômes de zéro réponse ; prouver le chemin avec `tcpdump`/`conntrack` sur l'hôte et pfSense ; persister les règles corrigées dans le dépôt (nftables). *P0 pour toute revendication Internet/DNS/apt/`pfSense-pkg` ; E02/E03 cœur (§4) peuvent tourner sans Internet externe. — **vérifié le 2026-12-16** : la cause racine était l'absence de règle hôte de masquerade/forward pour 10.10.10.0/24 (`cloud-nat.nft` jamais appliqué) ; persistée via `pfsense-ha-lab-nat.service` et persistance après redémarrage vérifiée, contrôles DNS/TCP/HTTPS des invités réussis ; preuves `results/raw/20261216T133414Z-m2-r01/` (`host-nat-diagnosis.txt`, `guest-connectivity.txt`, `reboot-persistence.txt`), sauvegarde de configuration `20261216T133613Z` SHA-256 fw1 `118c5f4a06abbe358b1218120b7f7cc43c330354a212dee41f3584bfa830f0f0`, fw2 `f90d05ab8460d27da861d0502e449473e81c9757726bd1dcf2e6e934c7a595e4` — **revérifié le 2026-12-17 après la régression #108** : br_netfilter traversait deux fois les trames pont→macvlan cloud-shim (passe pontée puis passe routée), liant conntrack/NAT à la passe pontée si bien que l'égression des VM sortait sans SNAT après le changement de bail Wi-Fi de l'hôte ; corrigé durablement en désactivant `net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}` (sysctl.d + modules-load.d, réaffirmés par le loader NAT au rechargement, vérifiés par host-bridges/root-bootstrap), preuves `results/raw/20261217T020440Z-m2-r02/` (FW1/FW2 ping/DNS/TCP/HTTPS, contrôles conteneurs, capture étiquetée cloud-shim vs wlp0s20f3 montrant le SNAT 172.27.156.107, persistance), sauvegarde de configuration `20261217T020335Z` SHA-256 fw1 `e26afb5e56a5bd31506cb58773e5551f5f4bc0411be73fd42d539d5b648d39a5`, fw2 `c1f2827e9a367ee5744cc724c5fe931ca21502bc396a63abac2481d93b3c55ca` |
| #14 | P1 | Prérequis `sudo` de pfSense-pkg / Ansible : faire fonctionner la voie d'automatisation `pfsensible.core` sur les invités pfSense (p. ex. prérequis pkg-sudo) de façon reproductible, consignés en scripts/playbooks dans le dépôt — **vérifié le 2026-12-16** : chargement hors ligne du sudo avec paquets épinglés et SHA-256 vérifié sur les deux nœuds (aucun enregistrement DNS A/AAAA du dépôt), `check-ha.yml` code de sortie 0 avec PLAY RECAP `fw1`/`fw2` `ok=7 changed=0 failed=0` ; épinglages dans `infra/ansible/pfsense-packages.yml` et `requirements.yml` |

### M3 — Configuration HA et services — **terminé et vérifié le 2026-12-17** (#15 le 2026-12-16, #17 le 2026-12-17, #16 le 2026-12-17)

| Issue | Priorité | Travail |
|---|---|---|
| #15 | P0 | pfsync / XMLRPC / CARP (portes G3–G5) : Filter Host IDs, synchronisation d'état, synchronisation de configuration FW1→FW2 uniquement, VIP CARP LAN+WAN ; snapshot `ha-working` quand G3–G5 passent ensemble — **vérifié le 2026-12-16** : trois règles SYNC sur les deux nœuds, pings SYNC dans les deux sens, `pfsync0` UP/RUNNING `syncdev: vtnet2` avec `syncpeer` croisés et `syncok=1` ; `pfctl -sc` n'affiche que les Creator IDs `1` et `2` ; cible XMLRPC sur FW1 uniquement (mot de passe masqué) et alias sonde `HA_SYNC_PROBE_M3` arrivé sur fw2 en 3,753 s / 3,5 s à la réexécution (limite 10 s), FW2 sans cible ni identifiants ; FW1 MASTER / FW2 BACKUP sur LAN VHID1 10.10.20.254 et WAN VHID2 10.10.10.254, aucun INIT/double-MASTER ; `verify-ha.yml` `ok=16 changed=0 failed=0` sur les deux ; snapshot de paire `ha-working` (disk-only, VM à l'arrêt) avec sauvegarde de configuration `20261216T180748Z` SHA-256 fw1 `2b53a2a0dbe1a20af4144a42661e7a3b51e298a73536936f895a2b924057a62d`, fw2 `3f559f3f611b4759b152e55c74ad3b69c8ce7c7f73674b3397928d99f82c06bd` |
| #16 | P0 | Kea HA, NAT vers la VIP WAN, DNS et services (porte G6) : baux DHCP via la VIP CARP LAN, Kea HA en ligne des deux côtés, NAT sortant traduit vers la VIP CARP WAN, le client atteint le web/DNS (et Internet une fois #13 prouvé) ; snapshot `services-ready` — **vérifié le 2026-12-17** : paire mise à niveau en place vers CE 2.9.2 (FW2 puis FW1 via maintenance CARP ; snapshot de retour `ha-working` 2.7.2 conservé) ; `services-ready.yml`/`verify-services.yml` (PR #126) configurent Kea DHCPv4 HA primaire fw1/standby fw2 (TCP 8765 sur SYNC), pool LAN 10.10.20.150–199 passerelle/DNS 10.10.20.254, NAT sortant hybride vers la VIP WAN 10.10.10.254, Unbound sur la VIP LAN + lo0 avec `web.lab.local` → 10.10.20.10 ; baux DHCP réels .150/.151 via la VIP LAN, DNS via VIP et lab-dns renvoie 10.10.20.10, état HTTPS client NATé vers 10.10.10.254, verify-services PASS sur les deux, verify-ha ok=16 changed=0, connectivité 26/26 PASS ; snapshot `services-ready` (disk-only, deux VM arrêtées) créé et revérifié après redémarrage ; sauvegarde de configuration `20261217T084126Z` SHA-256 fw1 `be03cc5c5915ff7be33c457e8ff9eff4d42355bf6f577c5a795c401717efca06`, fw2 `1d14a34a1997597c36a857119a686a162cc58361be19855ac4ad0235077a158c` |
| #17 | P1† | Conteneurs satellites + décision instructeur topologie/équivalence : `web`/`dns`/`client`/`syslog` (+ `kali` optionnel) en macvlan/`br-lan` et testeur cloud sur `br-cloud` ; confirmer les écarts d'équivalence D1/D2 avec l'instructeur (§6). **Décision résolue/approuvée le 2026-12-15** (architecture hybride non-VirtualBox acceptée) ; les conteneurs eux-mêmes sont **déployés/vérifiés le 2026-12-17** (PR #106 six conteneurs épinglés par digest en marche aux IP fixes ; PR #122 `wan-vip-icmp.yml` + `check-connectivity.sh` : 26/26 PASS, ping VIP WAN synchronisé ; sauvegarde de configuration `20261217T031152Z` SHA-256 fw1 `65c938b4a4bd4df01d9e4ba96f57e3b6f5f1c150791ea0ffb3dc741979206b8a`, fw2 `b41820979778fe38248360dfb1644ca31fe58c70a5e68083e0364b5b9bfda12a` ; #16 services-ready vérifié le 2026-12-17). †Les conteneurs bloquent les tests client/web. |

### M4 — Harnais et expériences — **terminé le 2026-12-17, E04 rétablie le 2026-12-18 : harnais #18 vérifié ; E01–E08 prouvées (E04 n=10, H2 soutenue ; E08 n=25 bonus)**

| Issue | Priorité | Travail |
|---|---|---|
| #18 | P0 | Harnais : porte d'état stable (`check_steady_state.sh`), collecteur de preuves (`collect_evidence.sh`, schéma selon #5), injecteur de panne (`inject_fault.sh`) — exercés de bout en bout, sans aide (porte G7) — **vérifié le 2026-12-17** : PR #121 durcit `inject_fault.sh` (dry-run/confirmation/éjection sûrs) + tests ; PR #125 installe la clé SSH admin du harness via ssh-keygen validé + phpshell/base64/local_user_set (Ed25519 + ECDSA vérifiés en réel, réexécution changed=0) ; PR #129 implémente `check_steady_state.sh` en lecture seule (rôles CARP, IDs/syncok pfsync, Kea actif/session HA 8765, fenêtre 20 pings VIP LAN ; 9 tests ; réel 17 PASS en 19,8 s) ; PR #130 bascule les pannes de lien E05 sur libvirt `domif-setlink` non privilégié (`fw1-up` démarre/remet les liens up) avec 12 tests ; tests de panne réels `planned-fw1`, `poweroff-fw1`+`fw1-up`, `fw1-lan/wan/sync-down`+`fw1-up` tous exercés et restaurés en état stable ; `collect_evidence.sh` validé sur les runs M2 ; runbook `docs/en|fr/runbooks/harness.md` ; `services-ready` rafraîchi pour inclure la clé SSH (sauvegarde de configuration `20261217T105057Z` SHA-256 fw1 `f986c2f263dc44645c90f1a6ee3a77945503cefaa7e01462447ad9b3d31777e7`, fw2 `a042890cbddaba687ffe291b9343d44b9b3f2e7c261d6b89337723d1e32094f1`). E01–E08 (#19–#26) ont suivi : E01–E08 prouvées (E04 avait été dé-scopée le 2026-12-17 puis rétablie/vérifiée le 2026-12-18) |
| #19 | P0 | E01 baseline + latence de synchronisation XMLRPC (première expérience ; précondition pour E02–E07) — **vérifié le 2026-12-17** : n=5, tout passe (`20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`) ; latence médiane de création d'alias 1,609 s (IQR 0,010, 1,592–1,740), suppression 1,509 s (IQR 0,113, 1,439–1,611) ; CARP inchangé, Host IDs pfsync 1+2 |
| #20 | P1 | E02 bascule planifiée (mode maintenance) — **vérifié le 2026-12-17** : n=10, tout passe (`20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10`) ; coupure ping de bascule/retour médiane 0,000 s ; prise en charge FW2 1,093 s (IQR 0,412, 0,421–1,601), reprise FW1 1,389 s (IQR 1,335, 0,532–2,034) ; aucune défaillance des sondes web/TCP VIP |
| #21 | P1 | E03 bascule non planifiée (coupure d'alimentation) — **vérifié le 2026-12-17** : n=10, tout passe (`20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10`) ; coupure LAN 2,920 s (IQR 0,364, 2,505–3,336), WAN 3,025 s (0,364, 2,503–3,336), retour 0,000 s dans les deux sens ; prise en charge FW2 3,066 s (0,475, 2,722–3,449), démarrage FW1 jusqu'à MASTER 41,452 s (1,977, 40,379–47,863) ; rétrogradation 0, aucun double-MASTER |
| #22 | P1 | E04 ablation pfsync (snapshot dérivé `services-ready-pfsync-off`) — **rétablie à la demande de l'utilisateur le 2026-12-18 et vérifiée** : n=5 par cellule (10 runs), tous `outcome_matches=true`, **H2 soutenue** (ON ≥4/5 de survie : 5/5 ; OFF ≥4/5 de rupture : 5/5). ON `services-ready`, runs `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05` : SSH 5/5 (60/60 ticks ; intervalle max entre ticks médian 4,385 s, IQR 0,035), iperf3 5/5 (150 077 440 octets, retransmissions médiane 116, 97–141), états correspondants FW2 10 avant/10 après, coupure VIP LAN médiane 2,712 s (IQR 0,001), prise en charge FW2 2,984 s. OFF `services-ready-pfsync-off` (dérivé le 2026-12-18 avec `e04-pfsync-off.yml` ; porte vérifiée au démarrage `STEADY_STATE_PFSYNC=off` 17/17 PASS, réexécution `changed=0` ; SHA-256 de configuration fw1 `7654247673c74e722df96f7c99b02349d067a370cba9feef46acba65a5c27784` fw2 `72796ff1af61f2bdf21cbbbf1a87e8ffa992eedf8322a3e64e54acb922221f34`, sauvegarde `20261218T002230Z`), runs (chronologiques) `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02` : SSH casse 5/5 (sortie 255 après 5–6 ticks), iperf3 casse 5/5 (timeout tué à 95 s, code -9), états correspondants FW2 0 avant/0 après (base FW1 10), coupure VIP LAN médiane 2,921 s (IQR 0,414), prise en charge FW2 3,066 s. Trafic : `lab-e04-server` 10.10.10.102 via `harness/e04-server.sh` (sshd à clé uniquement + iperf3), boucle SSH de 1 s pendant 60 ticks, iperf3 `-t 60 -b 20M -J` (plafond de débit pour éviter de saturer la NIC virtuelle), FW1 éteint en pleine session. PR de préparation/preuve #164 (porte/playbook/serveur), #165 (correctif), #166 (analyseur), #167 (preuves ON), #168 (preuves OFF) |
| #23 | P1 | E05 perte de lien (asymétrie LAN/WAN/SYNC) — **exécutée le 2026-12-17**, 15 runs (5/cellule ; cellule dans `fault` des métadonnées). LAN-down : FW2 MASTER sur les deux VIP 5/5, rétrogradation FW1 +240 5/5, coupure VIP LAN 3,127 s (IQR 0,623, 2,711–3,336), ping WAN continu (anomalies : instantané final des rôles valide seulement 2/5, FW1 transitoirement vhid1 BACKUP/vhid2 MASTER après restauration ; `syncok` pfsync de FW1 à 0 en r04 pendant >60 s). WAN-down : **H4 non soutenue** (FW2 MASTER seulement WAN vhid2, FW1 a gardé LAN vhid1 MASTER, rétrogradation 0), coupure WAN 2,712 s (0,417, 2,503–3,128), LAN continu ; les 5 runs au motif en échec sont des mesures valides. SYNC-down : aucun déplacement de VIP, aucune perte de ping, alias absent de FW2 pendant la coupure SYNC, syncok/réplication rétablis après remontée, alias manqué propagé à la prochaine sauvegarde FW1, motif 5/5 |
| #24 | P1 | E06 bascule Kea DHCP HA — **vérifié le 2026-12-17** : 10 runs, tout passe (témoin `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05` ; panne `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`) ; le témoin offre .150 avec passerelle/DNS VIP .254, server-id .252, délai jusqu'au bail 0,575 s (0,571–1,177), bail actif sur les deux nœuds, aucun doublon ; panne : délai depuis l'extinction 62,253 s (IQR 1,231, 61,058–63,092 ; cohérent avec le max-response-delay 60 s de Kea), 21–24 essais, server-id .253, bail sur FW2 pendant la panne et convergé après redémarrage, pairs Kea HA en ligne avant/après |
| #25 | P1 | E07 port-forward sur la VIP WAN — **vérifié le 2026-12-17** : 7 runs, tout passe (principaux `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05` ; contrôles négatifs `20261217T173216Z-e07-r06` **remplacé** et `20261217T182812Z-e07-r07`) ; VIP CARP WAN 10.10.10.254:8080 marqueur vérifié, FW2 MASTER ~3 s, coupure 3,078–3,227 s médiane 3,155 s, 21 requêtes servies pendant l'arrêt de FW1, queue propre 20 s après retour ; contrôle négatif sur l'IP WAN physique de FW1 10.10.10.11 fonctionnait avant la panne et a échoué pendant l'arrêt de FW1 (0 succès). r07 remplace r06 (snapshot documenté `services-ready-e07`, règle reliée à chaud, boucles parallèles à 1 req/s) : base 4 succès à intervalle 1,0 s, 21 échantillons hors fenêtre tous en échec, queue propre, base VIP 0 ; r06 conservé inchangé (0 succès, 5 échecs) |
| #26 | P2 | E08 sensibilité temporelle (économie advbase/skew) — optionnel/bonus, seulement selon §4/§6. **Vérifié le 2026-12-17 : 25/25 runs valides** (`passed=True`) depuis `services-ready-timingA/B/C` vérifiés au démarrage (état stable PASS, pfsync syncok 1). A (base 1, skew 1/101, n=10) : interruption de basculement médiane 2,817 s (IQR 0,416, 2,504–3,336), prise en charge FW2 3,103 s, retour 0,000 s, repos 0,967 CARP/s, 0 flap. B (base 2, skew 1/101, n=10) : interruption 5,207 s (0,394, 4,375–5,832), prise en charge 5,541 s, battements 0,500/s (moitié de A), 0 flap. C (base 1, skew 100/200, n=5) : interruption 3,336 s, prise en charge 3,400 s (+0,297 s vs A), 0,717/s avec espacement d'annonce 1,399 s, 0 flap. H8 soutenue pour l'échelle A→B (ratio 1,85, +2,39 s ; ratio de battements 0,517) ; C ralentit l'espacement d'annonce à 1,399 s mais ne déplace la prise en charge que de ~+0,30 s et l'interruption que de ~+0,52 s vs A, donc l'affirmation sur le skew ne tient que dans cette marge |

### M5 — Rapport, vidéo et soutenance

| Issue | Priorité | Travail |
|---|---|---|
| #27 | P0 (M5) | Rapport final écrit **à partir des preuves**, noms/matricules complétés, vidéo de 3 minutes, signature de l'instructeur sur les écarts d'équivalence et la soumission. **Statut 2026-12-17 : en attente** (rapport, vidéo et signature pas encore livrés) |

## 4. Règles d'ordre et de séquençage (« corriger d'abord ce qui ne va pas »)

- **Aucune expérience avant la fin de la configuration M3 — et la preuve
  complète de G1/G2/G6.** M0/M1 sont terminés (2026-12-15 ; M2 vérifié le
  2026-12-16), M3 est terminé et vérifié le 2026-12-17 (#15/#17/#16,
  `services-ready`, CE 2.9.2). Le harnais M4 (#18 : porte d'état stable,
  collecteur de preuves, injecteur de panne, SSH non interactif) est vérifié
  le 2026-12-17 et E01–E08 ont depuis tourné dessus. Un run
  d'expérience sur un état hôte éphémère n'est pas répétable, donc ne serait
  pas une preuve.
- **Chemin critique :** `M0 → M1 → M2 → M3 (tous terminés/vérifiés le
  2026-12-17) → M4 → M5`. Les revendications dépendant d'Internet, Kea HA,
  DNS et NAT vers la VIP WAN sont débloquées ; le harnais M4 (#18) est
  vérifié le 2026-12-17 et E01–E08 sont prouvées (E04 rétablie et vérifiée le
  2026-12-18).
- **E01 avant E02–E07.** E01 (#19) est la preuve de baseline/XMLRPC que l'état
  stable et la synchronisation fonctionnent ; chaque expérience ultérieure se
  restaure depuis l'état qu'E01 valide. Au sein de M4, suivre l'ordre
  numérique sauf déviation justifiée consignée dans l'issue.
- **E08 seulement si E01–E07 sont complètes ou explicitement dé-scopées.**
  E01–E03 et E05–E07 étaient prouvées et E04 était dé-scopée à ce moment-là
  (2026-12-17 ; rétablie et vérifiée le 2026-12-18) avant le début d'E08, donc
  E08 (#26) a tourné comme étude temporelle bonus jusqu'au bout (25/25
  valides) sans jamais évincer le rapport.
- **M3 #15/#16/#17 précèdent #19.** E01/E02+ exigent une HA fonctionnelle
  (G3–G5) et l'état services-ready (G6) ; #15/#17 sont vérifiés
  (2026-12-16/17), #16 est vérifié avec `services-ready` (2026-12-17), donc
  ces préconditions sont remplies. Le harnais M4 #18 est vérifié le
  2026-12-17 et E01–E08 sont prouvées.
- **Les conteneurs (#17) et services (#16) sont en service (vérifié le
  2026-12-17).** Six conteneurs épinglés par digest tournent aux IP fixes avec
  26/26 connectivité ; Kea DHCP HA, DNS via VIP LAN et NAT sortant vers la VIP
  WAN sont vérifiés ; E06/E07 et tous les tests client/web/cloud sont
  débloqués avec le harnais M4 vérifié.
- **M2 #13 est nécessaire pour les revendications Internet/apt/pkg et DNS,
  pas strictement pour le cœur E02/E03.** La bascule CARP planifiée/non
  planifiée sur les segments internes n'exige aucune joignabilité externe ;
  le NAT-vers-VIP-WAN-vers-Internet et l'installation de paquets, si.
- **Les snapshots conditionnent la promotion :** `fw1-clean`/`fw2-clean`/
  `fw-clean` (M1, **désormais présents sur les deux domaines**) →
  `ha-working` (M3/#15, retour 2.7.2, présent le 2026-12-16) →
  `services-ready` (M3/#16, **présent sur les deux domaines le 2026-12-17,
  référence 2.9.2 pour les runs M4**) → snapshots dérivés par expérience
  (`services-ready-pfsync-off` pour E04, créé le 2026-12-18 ;
  `services-ready-e07`, `services-ready-e07-phys`,
  `services-ready-timingA/B/C` pour E07/E08). Ne jamais écraser un snapshot
  sur place ; en dériver un nouveau.

## 5. Portes de construction G0–G7

Les portes sont telles que définies dans
`docs/fr/01-research-protocol.md` ; le tableau ajoute l'issue ou les issues de
remédiation qui ferment chaque porte et la preuve requise — une porte n'est
passée qu'avec cette preuve liée à son issue/PR.

| Porte | Critère (protocole) | Issue(s) de clôture | Preuve requise |
|---|---|---|---|
| G0 hôte | KVM/libvirt présents ; inventaire consigné ; marge disque revérifiée | #2, #8, #10 | Inventaire vérifié du 2026-12-15 (ce dépôt) ; `virsh -c qemu:///system list --all` montrant `fw1`/`fw2` définies ; chiffres disque montrant la marge |
| G1 ponts | `br-lan`/`br-sync`/`br-cloud` + shims persistent ; conteneur jetable joignable sur LAN et cloud | #9, #11, #12 | Configuration réseau versionnée dans le dépôt (faite en M1 : profils NM `lab-*` en autoconnect + sysctl persistés, vérifiés VM à l'arrêt / démarrage test fw1) ; **persistance après un vrai redémarrage vérifiée le 2026-12-16** (`ip -br link`/`ip addr`, `ip_forward=1`, `pfsense-ha-lab-nat.service` démarré automatiquement ; voir `results/raw/20261216T133414Z-m2-r01/reboot-persistence.txt`) ; joignabilité des conteneurs vérifiée le 2026-12-17 (`infra/docker/check-connectivity.sh` : 26/26 PASS dont client→lan-shim et cloud-tester→cloud-shim ; bail DHCP/DNS via VIP vérifiés par #16 services-ready le 2026-12-17) |
| G2 golden FW1/FW2 | Installations fraîches, ordre d'interfaces identique, ping SYNC dans les deux sens | #7, #10, #11 | Trace de reconstruction (#7) ; snapshots `fw1-clean`, `fw2-clean`, `fw-clean` listés par `virsh snapshot-list` (**fait le 2026-12-15**, vérification golden 10 PASS / 0 FAIL / 0 SKIP) ; ping SYNC dans les deux sens ; SHA-256 de configuration consigné (jamais `config.xml` dans git ; sauvegardes hors du dépôt, `…/backups/20261215T102415Z`, `SHA256SUMS` vérifié) |
| G3 pfsync | Les deux Filter Host IDs dans l'état de synchronisation d'état sur les deux nœuds | #15 | **Vérifié le 2026-12-16** : `pfctl -sc` sur les deux nœuds n'affiche que les Creator IDs `1` et `2` (aucun ancien ID aléatoire) ; `pfsync0` UP/RUNNING `syncdev: vtnet2`, `syncpeer` croisés, `syncok=1` ; pings SYNC dans les deux sens |
| G4 XMLRPC | Un alias créé sur FW1 apparaît sur FW2 | #15, prouvé par #19 | **Vérifié le 2026-12-16** : cible de synchronisation sur FW1 uniquement (mot de passe masqué) ; alias sonde `HA_SYNC_PROBE_M3` apparu sur FW2 en 3,753 s (3,5 s à la réexécution, limite 10 s), supprimé/absent des deux ; FW2 sans cible ni identifiants ; le log de sondage E01 a été livré le 2026-12-17 (n=5 tours création/suppression d'alias) |
| G5 CARP | FW1 MASTER / FW2 BACKUP pour les deux VIP ; ni INIT, ni double-MASTER | #15 | **Vérifié le 2026-12-16** : FW1 MASTER / FW2 BACKUP sur LAN VHID1 10.10.20.254 et WAN VHID2 10.10.10.254 (advskew 1 vs 101), `carp.allow=1`, `demotion=0`, `preempt=1` ; `verify-ha.yml` `ok=16 changed=0 failed=0` sur les deux ; snapshot `ha-working` existant |
| G6 services | Bail via la VIP ; Kea HA en ligne ; NAT via la VIP WAN ; le client atteint Internet + web | #16, #13, #17 | **Vérifié le 2026-12-17 sur CE 2.9.2** : bail DHCP 10.10.20.150/.151 via la VIP LAN depuis 10.10.20.252 (passerelle/DNS 10.10.20.254, 7200 s) ; Kea DHCPv4 actif sur les deux nœuds avec écouteurs TCP 8765 et session HA établie 172.16.20.1↔.2 ; `verify-services.yml` PASS ; règle NAT `nat on vtnet0 inet from 10.10.20.0/24 to any -> 10.10.10.254` avec état HTTPS client `10.10.10.254 (10.10.20.100) -> 104.20.23.154:443` ; DNS `web.lab.local` → 10.10.20.10 via VIP et lab-dns ; snapshot `services-ready` créé |
| G7 harnais | E01 s'exécute de bout en bout sans aide | #18, #19 | **Réussi le 2026-12-17** : `check_steady_state.sh` PASS en réel (17 contrôles, 19,8 s ; 9 tests), `inject_fault.sh` dry-run/confirmation/pannes libvirt testés (planifié, extinction, LAN/WAN/SYNC + restauration ; 12+ tests), clés SSH non interactives (Ed25519+ECDSA), `collect_evidence.sh` schéma/append-only validé sur les runs M2 ; E01 exécutée de bout en bout sans aide (n=5, `results/raw/20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`, porte d'état stable 17/17 à chaque run, médiane/IQR rapportés) |

## 6. Décisions ouvertes / blocages (pour l'utilisateur / l'instructeur)

1. **Confirmation par l'instructeur des écarts d'équivalence KVM/conteneurs
   (#17) — résolue/approuvée le 2026-12-15.** Les écarts D1 (KVM au lieu de
   VirtualBox) et D2 (conteneur dnsmasq au lieu d'une VM AD/DNS), ainsi que
   les satellites en conteneurs en général
   (`docs/fr/04-equivalence-matrix.md`), ont été confirmés avec l'instructeur
   le 2026-12-15 comme acceptables pour le Sujet 8 : l'architecture hybride
   (VM pfSense KVM/libvirt + services satellites conteneurisés au lieu de VM
   VirtualBox/Windows/AD/Elastic littérales) est acceptée. La
   *revendication d'équivalence* est donc close sur cette base ; la
   construction des conteneurs satellites eux-mêmes a été achevée et vérifiée
   au titre de #17 (2026-12-17).
2. **Approche d'automatisation root (#12) — résolue et exécutée le
   2026-12-15.** La configuration privilégiée de l'hôte passe par un seul
   point d'entrée relu et sans argument, `infra/kvm/root-bootstrap.sh`,
   autorisé uniquement via le fichier `sudoers` à périmètre limité
   `/etc/sudoers.d/90-pfsense-ha-lab` permettant ce seul script exact (aucun
   `NOPASSWD:ALL`, aucun dialogue polkit graphique `pkexec` dans le chemin de
   construction). Le bootstrap a été exécuté avec succès (#12 clos/livré) :
   il a installé les paquets hôte manquants, persisté les profils
   NetworkManager et le sysctl, et sa réexécution est idempotente.
3. **Portée d'E08 et d'Elastic (#26 et matrice).** Confirmer si la sensibilité
   temporelle E08 et une pile Elastic complète sont dans le périmètre, des
   objectifs bonus, ou dé-scopés. Par défaut jusqu'à décision : E08 P2/bonus,
   Elastic remplacé par le conteneur `syslog` (fidélité partielle, selon la
   matrice). **E08 résolue par exécution le 2026-12-17** : elle a tourné comme
   étude bonus P2 (25/25 runs valides, voir #26) ; la question Elastic reste
   telle que documentée.
4. **Langue du rapport et plan vidéo (#27).** Langue(s) de soumission du
   rapport final (EN, FR ou bilingue), qui apparaît dans la vidéo de
   3 minutes, et comment noms/matricules et signature de l'instructeur sont
   consignés. Le squelette du rapport existe en bilingue
   (`report/main.fr.md` / `report/main.en.md`) ; la décision fixe l'artefact
   de soumission, pas les preuves.

## 7. Définition de « terminé », par jalon

- **M0 terminé quand :** #3 modèles/protection sont actifs (`main` PR
  uniquement), #4 CI est requise et verte sur une PR de test, #5 la politique
  de preuve est fusionnée, #2/#7/#8 sont fusionnées (README/inventaire
  véridiques, trace d'installation telle que construite, audit de dérive
  clos ou daté), et `make check` passe sur `main`.
  **M0 est marqué terminé le 2026-12-15.**
- **M1 implémenté/vérifié en conditions réelles (2026-12-15 ; #9–#12 clos) :**
  les profils/sysctl NetworkManager persistants sont appliqués depuis la
  configuration versionnée (#9/#11/#12, bootstrap à périmètre limité exécuté),
  FW1/FW2 ont été vérifiées (10 PASS / 0 FAIL / 0 SKIP) et les snapshots
  golden `fw1-clean`/`fw2-clean`/`fw-clean` ainsi que des sauvegardes de
  configuration hors du dépôt existent (#10), VM laissées à l'arrêt, SYNC
  pingant dans les deux sens prouvé lors du run golden (G2). **Persistance
  après redémarrage vérifiée le 2026-12-16** (profils/shims, `ip_forward`,
  service NAT) ; **joignabilité des conteneurs vérifiée le 2026-12-17**
  (`infra/docker/check-connectivity.sh` : 26/26 PASS ; DNS via VIP reste #16).
- **M2 terminé quand :** le chemin #13 est prouvé par des captures
  `tcpdump`/`conntrack` jointes à l'issue et la correction persistée dans le
  dépôt (plus aucun mystère de zéro réponse inexpliqué), et les prérequis
  Ansible/`pfsensible.core` #14 tournent de façon reproductible sur les deux
  invités.
  **M2 vérifié le 2026-12-16 :** chemin #13 prouvé (preuves
  `results/raw/20261216T133414Z-m2-r01/`) avec la correction persistée, et
  #14 exécuté en lecture seule sur les deux invités (`changed=0`).
- **M3 terminé quand :** G3–G5 sont prouvées et `ha-working` existe (#15,
  **vérifié le 2026-12-16**), G6 est prouvée et `services-ready` existe
  (#16, **vérifié le 2026-12-17**), les conteneurs satellites tournent à
  leurs IP fixes (#17, vérifié le 2026-12-17, matrice 26/26 PASS), et la
  décision instructeur du §6.1 est consignée (acceptée, ou VM réajoutées).
  **M3 est terminé et vérifié le 2026-12-17 ; le harnais M4 #18 est vérifié
  le 2026-12-17 ; les expériences M4 E01–E08 sont prouvées (E04 rétablie le
  2026-12-18), donc M4 est terminé.**
- **M4 terminé quand :** le harnais #18 passe G7 sans aide ; E01 (#19) remplit
  ses critères de réussite à n=5 ; E02–E07 (#20–#25) ont chacune leurs
  répétitions dans `results/raw/<run-id>/` avec médiane/IQR/min/max rapportés ;
  E08 (#26) est soit prouvée, soit formellement dé-scopée dans son issue.
  **M4 terminé le 2026-12-17, E04 close le 2026-12-18 :** G7 réussi ; E01–E08
  prouvées (E04 n=10, H2 soutenue ; E08 25/25, H8 soutenue avec la réserve de
  marge du profil C). M5 (#27 rapport, vidéo, signature) reste en attente.
- **M5 terminé quand :** le rapport #27 (à partir des preuves,
  noms/matricules, écarts et limites énoncés) et la vidéo de 3 minutes sont
  soumis, et la signature de l'instructeur est consignée sur #17/#27.

## 8. Références croisées

- Protocole de recherche et portes G0–G7 : [`docs/fr/01-research-protocol.md`](01-research-protocol.md)
- Harnais M4 (porte d'état stable, pannes, preuves) : [`docs/fr/runbooks/harness.md`](runbooks/harness.md)
- Plan d'adressage : [`docs/fr/02-address-plan.md`](02-address-plan.md)
- Matrice d'équivalence (écarts D1/D2) : [`docs/fr/04-equivalence-matrix.md`](04-equivalence-matrix.md)
- Inventaire de l'hôte (vérifié le 2026-12-15) : [`docs/fr/00-host-inventory.md`](00-host-inventory.md)
- Politique de preuve : [`docs/fr/06-evidence-policy.md`](06-evidence-policy.md) (#5)
- Revue CodeRabbit : [`docs/fr/07-coderabbit.md`](07-coderabbit.md)
- Expériences E01–E08 : `experiments/E0X/README.fr.md`
