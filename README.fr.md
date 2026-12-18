# Laboratoire haute disponibilité pfSense — Sujet 8

[English](README.md) · **Rapport :** [EN](report/main.en.md) · [FR](report/main.fr.md) · **LaTeX :** [EN](report/main.en.tex) · [FR](report/main.fr.tex) · **Build :** [Makefile](report/Makefile)

Une grappe haute disponibilité reproductible de deux nœuds **pfSense CE 2.9.2** sur un seul hôte Linux KVM/libvirt, avec huit expériences protocolisées (**E01–E08**) et des preuves hachées append-only. La question : comment une paire de pare-feu à état se comporte-t-elle en maintenance planifiée, coupure d'alimentation, perte de lien et ablation de pfsync ?

## De quoi il s'agit et pourquoi

Un second pare-feu ne suffit pas à rendre un pare-feu à état hautement disponible. Trois éléments doivent basculer ensemble : l'adresse partagée (**VIP CARP**), l'état des connexions et du NAT (**pfsync**), et la configuration (synchronisation **XMLRPC**) ; le DHCP (**Kea HA**) doit continuer à délivrer des baux valides avec les options de la VIP.

> **Question de recherche :** une grappe pfSense à deux nœuds (CARP + pfsync + XMLRPC + VIP + Kea DHCP HA) sur un unique hôte KVM modeste peut-elle fournir un **basculement avec état et mesurable** — durée d'interruption quantifiée et survie des sessions établies — en maintenance planifiée, coupure d'alimentation non planifiée et pertes de lien ?

Le laboratoire conserve le cœur pare-feu à pleine fidélité (deux VM pfSense, trois cartes réseau chacune) et exécute les services satellites en conteneurs Docker macvlan sur les mêmes segments L2. Écarts déclarés : **D1** KVM/libvirt au lieu de VirtualBox ; **D2** un conteneur DNS au lieu d'Active Directory. Voir la [matrice d'équivalence](docs/fr/04-equivalence-matrix.md).

## Expériences et résultats en un coup d'œil

**94 runs de preuve validés :** 2 runs d'infrastructure M2 + 92 runs E01–E08 (n=5 par cellule ; n=10 pour les études temporelles). Chaque chiffre du [rapport](report/main.fr.md) cite ses run-ids sous `results/raw/<run-id>/`.

| Exp. | Question / panne | Résultat principal | Verdict |
|---|---|---|---|
| [E01](experiments/E01/README.fr.md) | État stable de base et synchronisation d'alias XMLRPC | Création d'alias 1,609 s / suppression 1,509 s en médiane ; CARP, pfsync et Kea sains ; 5/5 réussis | Base OK |
| [E02](experiments/E02/README.fr.md) | H1 : basculement planifié (mode maintenance) | Interruption ping 0,000 s à l'échantillonnage 0,2 s ; FW2→MASTER 1,093 s médiane ; retour 0,000 s ; 10/10 réussis | H1 soutenue |
| [E03](experiments/E03/README.fr.md) | H1 : coupure d'alimentation (`virsh destroy fw1`) | Interruption LAN/WAN 2,920 / 3,025 s médiane ; prise de relève FW2 3,066 s ; retour 0 ping perdu ; démarrage FW1→MASTER 41,452 s ; 10/10 réussis | H1 soutenue |
| [E04](experiments/E04/README.fr.md) | H2 : ablation pfsync ON vs OFF | ON 5/5 : SSH 60/60 ticks + iperf3 terminé (150 077 440 o), FW2 10 états ; OFF 5/5 : les deux cassent, FW2 0 état ; la VIP bascule dans les deux cas | H2 soutenue |
| [E05](experiments/E05/README.fr.md) | H4 : basculement selon la localisation de la panne (LAN / WAN / SYNC) | LAN-down déplace les deux VIP (démotion FW1 240) ; WAN-down ne déplace que la VIP WAN, LAN reste sur FW1 ; SYNC-down fige la réplication de configuration, aucune VIP ne bouge | H4 partielle (WAN-down infirme « toutes les VIP suivent ») |
| [E06](experiments/E06/README.fr.md) | H6 : basculement Kea DHCP HA | Bail témoin 0,575 s médiane ; après extinction FW1, bail valide sur FW2 après 62,253 s médiane (partner-down ≈60 s) | H6 soutenue |
| [E07](experiments/E07/README.fr.md) | H7 : continuité du port-forward sur la VIP WAN | Interruption HTTP liée à la VIP 3,155 s médiane ; 21 succès pendant l'arrêt de FW1 ; témoin négatif IP physique 21/21 échecs | H7 soutenue ; H3 partielle |
| [E08](experiments/E08/README.fr.md) | H8 : profils temporels CARP A/B/C | Interruption 2,817 / 5,207 / 3,336 s ; battements 0,967 / 0,500 / 0,717 par s ; advbase agit proportionnellement, effet skew petit mais mesurable | H8 soutenue (nuance skew) |

![E03 : interruption au basculement par coupure et temporisation CARP](report/figures/e03_failover_outage.png)

*Figure E03 — basculement par coupure d'alimentation (n=10) : interruption des VIP LAN/WAN, prise de relève et temps de démarrage FW1→MASTER.*

![E04 : survie des sessions pfsync ON vs OFF et nombre d'états FW2](report/figures/e04_pfsync_ablation.png)

*Figure E04 — ablation pfsync (n=5 par cellule) : survie SSH/iperf3 et états correspondants sur FW2, ON vs OFF.*

## Architecture

![Architecture logique du laboratoire pfSense HA](docs/assets/architecture.svg)

- **Chemin des données :** les clients LAN utilisent la VIP LAN `10.10.20.254` comme passerelle et DNS ; le nœud actif (FW1 MASTER) transmet et traduit le trafic sortant vers la VIP WAN `10.10.10.254`.
- **Synchronisation :** CARP annonce VHID 1 (LAN) et VHID 2 (WAN) ; pfsync et Kea HA utilisent le lien SYNC isolé `172.16.20.0/30` (sans IP d'hôte) ; XMLRPC copie la configuration FW1 → FW2 via le LAN.
- **Nœuds :** FW1 primaire `10.10.20.252` / `10.10.10.11` / `172.16.20.1` (skew 1, Creator ID pfsync 1) ; FW2 secondaire `10.10.20.253` / `10.10.10.12` / `172.16.20.2` (skew 101, Creator ID 2).
- **Services :** les conteneurs macvlan fournissent `web` `.10`, `dns` `.11`, `syslog` `.12`, `client` `.100`, `kali` `.101` optionnel (profil attack), `cloud-tester` `10.10.10.100` et `lab-e04-server` `10.10.10.102` optionnel (E04 seulement) ; le pool Kea est `.150–.199`.
- **Détails complets :** [plan d'adressage](docs/fr/02-address-plan.md) et §4 du [rapport](report/main.fr.md).

## Captures d'écran du laboratoire

![Statut CARP sur FW1 MASTER et FW2 BACKUP](docs/assets/screenshots/carp-status.png)

*`Status → CARP` en direct : FW1 est MASTER et FW2 BACKUP pour la VIP LAN `10.10.20.254` (VHID 1) et la VIP WAN `10.10.10.254` (VHID 2) ; les deux nœuds voient les Creator IDs pfsync 1 et 2.*

![Paramètres Kea DHCPv4 HA sur FW1 Primary et FW2 Standby](docs/assets/screenshots/kea-ha.png)

*Kea DHCPv4 HA en hot-standby : FW1 Primary (`172.16.20.1:8765`) et FW2 Standby (`172.16.20.2:8765`) échangent via le lien SYNC isolé.*

![Porte d'état stable 17/17 PASS](docs/assets/screenshots/steady-state-gate.png)

*Chaque run démarre après le succès 17/17 de `harness/check_steady_state.sh` — domaines, rôles CARP, pfsync, pairs Kea HA et joignabilité de la VIP LAN.*

## Comment les expériences produisent les preuves

![Pipeline de preuve : protocole → snapshot → porte d'état stable → panne → preuves → rapport](docs/assets/evidence-pipeline.svg)

Les protocoles et hypothèses sont fixés avant la mesure. Chaque run restaure un snapshot vérifié au démarrage, passe la porte à 17 contrôles, injecte une panne et écrit des artefacts immuables sous `results/raw/<run-id>/` ; l'analyseur hors ligne calcule médiane/IQR/min/max et les figures. Voir la [politique de preuve](docs/fr/06-evidence-policy.md), le [README results](results/README.fr.md) et le [runbook du harnais](docs/fr/runbooks/harness.md).

## Par où commencer

- **Première visite :** lire cette page, le diagramme d'architecture ci-dessus, puis le [rapport complet](report/main.fr.md) ([source LaTeX](report/main.fr.tex)).
- **Évaluateur / chercheur :** [protocole de recherche](docs/fr/01-research-protocol.md) → expériences ([E01](experiments/E01/README.fr.md) … [E08](experiments/E08/README.fr.md)) → [politique de preuve](docs/fr/06-evidence-policy.md) → [rapport Markdown](report/main.fr.md) / [LaTeX](report/main.fr.tex) → [script vidéo](docs/fr/runbooks/video-script.md).
- **Opérateur :** [runbook du harnais](docs/fr/runbooks/harness.md) → [restauration de snapshot](docs/fr/runbooks/snapshot-restore.md) → [basculement](docs/fr/runbooks/failover.md) → [réseau de l'hôte](docs/fr/runbooks/host-network.md) → [dépannage](docs/fr/runbooks/troubleshooting.md).
- **Contributeur :** [CONTRIBUTING](CONTRIBUTING.fr.md) → [plan de remédiation](docs/fr/05-remediation-plan.md) → [journal de construction](docs/fr/03-build-log.md) → [politique CodeRabbit](docs/fr/07-coderabbit.md) → [glossaire](docs/fr/glossary.md).

## Carte du dépôt

| Chemin | Contenu | Point d'entrée |
|---|---|---|
| [`docs/en`](docs/en) · [`docs/fr`](docs/fr) | Protocole, plan d'adressage, journal de bord, équivalence, remédiation, politique de preuve, glossaire | [protocole de recherche](docs/fr/01-research-protocol.md) |
| [`docs/en/runbooks`](docs/en/runbooks) · [`docs/fr/runbooks`](docs/fr/runbooks) | Harnais, snapshots, basculement, réseau hôte, dépannage, script vidéo | [runbook du harnais](docs/fr/runbooks/harness.md) |
| [`experiments`](experiments) | Protocoles E01–E08 : hypothèse, méthode, métriques, critères de réussite et résultats | [E04 ablation pfsync](experiments/E04/README.fr.md) |
| [`harness`](harness) | Porte d'état stable, injecteur de panne, collecteur de preuves, helper serveur E04 | [check_steady_state.sh](harness/check_steady_state.sh) |
| [`infra`](infra) | Domaines/ponts/images golden KVM, configuration pfSense Ansible, macvlan Docker | [README KVM](infra/kvm/README.fr.md) |
| [`results`](results) | Preuves brutes append-only (`raw/<run-id>/`), schéma de métadonnées et politique | [README results](results/README.fr.md) |
| [`report`](report) | Rapport final EN/FR (Markdown + LaTeX), Makefile et 8 figures | [report/main.fr.md](report/main.fr.md) |
| [`tools`](tools) | Analyseur hors ligne, contrôles preuves/schéma et helpers CI | [analyze_results.py](tools/analyze_results.py) |
| [`docs/assets`](docs/assets) | Diagrammes d'architecture et de pipeline de preuve, captures d'écran du laboratoire | [architecture.svg](docs/assets/architecture.svg) |

## Reproduire et vérifier

```bash
make check                    # i18n, repo/XML, hygiène, schéma des preuves, scripts et 181 tests Python
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/pfsense-analysis
make -C report                # build LaTeX ; requiert latexmk + xelatex (PDF ignorés par git)
```

La paire repose actuellement sur le snapshot vérifié au démarrage `services-ready` avec la porte d'état stable PASS. Les snapshots et hachés sont listés dans le [runbook snapshots](docs/fr/runbooks/snapshot-restore.md) ; les étapes de mesure complètes sont dans le [runbook du harnais](docs/fr/runbooks/harness.md).

## Statut et conventions

- **Statut (2026-12-18) :** M0–M4 terminés ; E01–E08 mesurées et documentées (94 runs validés) ; rapport EN/FR (Markdown + LaTeX) complet. Reste avant le tag `v1.0-report` : cours/enseignant, noms/matricules des membres, date de remise, URL de la vidéo ≤3 min enregistrée et validation de l'enseignant (suivi dans l'issue #27 et le [plan de remédiation](docs/fr/05-remediation-plan.md)).
- Le code, les scripts, les clés JSON et les tags de commit sont **en anglais uniquement** (canonique). Chaque fichier `.en.md` destiné aux humains a son jumeau `.fr.md` ; `make check-i18n` impose l'appariement.
- Les sauvegardes `config.xml` et secrets ne sont **jamais commités** ; seuls les SHA-256 figurent dans les métadonnées. Les dossiers `results/raw/<run-id>/` sont **append-only** : ne jamais modifier ni supprimer un run ; corriger en créant un nouvel identifiant de run qui référence l'ancien.
- Le flux de travail est **piloté par les issues et par PR uniquement** sur `main` protégée ; les PR restent ≤500 lignes modifiées et exigent les CI `hygiene`, `python`, `pr-policy` plus la revue. Voir [CONTRIBUTING](CONTRIBUTING.fr.md) et la [politique CodeRabbit](docs/fr/07-coderabbit.md).
