# Laboratoire haute disponibilité pfSense — Sujet 8

[English](README.md)

Laboratoire de recherche bilingue pour le **Sujet 8 : haute disponibilité
pfSense (CARP, pfsync, VIP, synchronisation de configuration XMLRPC)**.

## Le concept en une page

- Hyperviseur : **KVM/libvirt sur un hôte Linux** (architecture hybride sans
  VirtualBox confirmée acceptable par l'instructeur le 2026-12-15 ; écart par
  rapport à l'énoncé documenté dans `docs/fr/04-equivalence-matrix.md`).
- Deux VM pfSense (FW1 primaire, FW2 secondaire), 3 cartes réseau chacune,
  ordre d'interfaces identique : WAN / LAN / OPT1=SYNC.
- LAN `10.10.20.0/24`, VIP CARP `10.10.20.254` ; WAN `10.10.10.0/24`, VIP CARP
  `10.10.10.254` ; SYNC `172.16.20.0/30` (isolé, pare-feux uniquement).
- Passerelle/DNS des clients LAN = VIP CARP LAN. Le NAT sortant traduit vers
  la **VIP CARP WAN**.
- Les services LAN (web, DNS, client, attaquant, syslog) tournent en
  **conteneurs Docker** sur des réseaux macvlan attachés aux ponts hôte
  `br-lan` / `br-cloud`.
- Les expériences **E01–E08** sont protocolisées dans `experiments/`, avec
  injection de panne via `virsh` / contrôle de lien tap et preuves brutes
  append-only dans `results/raw/`.

## État du dépôt

**Phase 2 en cours — jalons de remédiation M0 et M1 terminés
(2026-12-15) ; ensuite M2.** La conception et la documentation sont
complètes ; l'hôte dispose de KVM/libvirt, Docker et Ansible installés
(installation unattended de pfSense CE 2.7.2 résolue), et les configurations
de base de FW1/FW2 sont installées sur leurs disques. M1 a livré le réseau du
labo persistant sous NetworkManager (`lab-br-lan`/`lab-br-sync`/
`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim`, autoconnect ; sysctl
`ip_forward=1`), les scripts de provisioning sous `infra/kvm/provision/`,
le bootstrap root unique, sans argument et à périmètre limité
`infra/kvm/root-bootstrap.sh`, et l'état golden : `verify` 10 PASS /
0 FAIL / 0 SKIP, sauvegardes de configuration exportées hors du dépôt vers
`/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z` (mode
0700/0600, `SHA256SUMS` vérifié), et snapshots golden `fw1-clean`,
`fw2-clean` et `fw-clean` sur les deux domaines. Les VM sont laissées à
l'arrêt ; les ponts sont en `DOWN`/`NO-CARRIER` et les shims en
`LOWERLAYERDOWN` jusqu'à ce qu'une VM fournisse une porteuse, puis se
reconnectent automatiquement. Il n'existe encore ni expériences ni runs de
preuve dans `results/raw/` ; un test en conditions réelles de persistance
après redémarrage de l'hôte reste à faire. Travaux suivants : NAT hôte /
chemin Internet de M2 (#13) et prérequis paquets/Ansible pfSense (#14). Le
plan de remédiation ordonné (issues #1–#27, portes G0–G7) est
[`docs/fr/05-remediation-plan.md`](docs/fr/05-remediation-plan.md) ; les
règles de preuve sont dans
[`docs/fr/06-evidence-policy.md`](docs/fr/06-evidence-policy.md). Faits hôte
vérifiés : [`docs/fr/00-host-inventory.md`](docs/fr/00-host-inventory.md).

Flux de travail : **piloté par les issues, PR uniquement** — `main` est
protégée et les fusions exigent les contrôles signalés (à commencer par
`make check`) et l'approbation CodeRabbit sur la tête courante (ou une
dérogation humaine documentée). Voir [`CONTRIBUTING.fr.md`](CONTRIBUTING.fr.md),
[`docs/fr/07-coderabbit.md`](docs/fr/07-coderabbit.md) et la politique de
preuve ci-dessus.

```bash
make check        # paires bilingues, structure, sanité XML (hors ligne, sans téléchargement)
make help
```

## Carte de la documentation

| Domaine | Français | English |
|---|---|---|
| Inventaire de l'hôte | `docs/fr/00-host-inventory.md` | `docs/en/00-host-inventory.md` |
| Protocole de recherche | `docs/fr/01-research-protocol.md` | `docs/en/01-research-protocol.md` |
| Plan d'adressage | `docs/fr/02-address-plan.md` | `docs/en/02-address-plan.md` |
| Journal de bord | `docs/fr/03-build-log.md` | `docs/en/03-build-log.md` |
| Matrice d'équivalence | `docs/fr/04-equivalence-matrix.md` | `docs/en/04-equivalence-matrix.md` |
| Plan de remédiation | `docs/fr/05-remediation-plan.md` | `docs/en/05-remediation-plan.md` |
| Politique de preuve | `docs/fr/06-evidence-policy.md` | `docs/en/06-evidence-policy.md` |
| Revue CodeRabbit | `docs/fr/07-coderabbit.md` | `docs/en/07-coderabbit.md` |
| Contribution | `CONTRIBUTING.fr.md` | `CONTRIBUTING.en.md` |
| Glossaire | `docs/fr/glossary.md` | `docs/en/glossary.md` |
| Procédures | `docs/fr/runbooks/` | `docs/en/runbooks/` |
| Expériences E01–E08 | `experiments/E0X/README.fr.md` | `experiments/E0X/README.en.md` |
| Squelette du rapport final | `report/main.fr.md` | `report/main.en.md` |

## Conventions

- Code, scripts, clés JSON et tags de commit : **anglais uniquement**
  (canonique).
- Chaque fichier `.en.md` a son jumeau `.fr.md` ; `make check-i18n` le vérifie.
- Les sauvegardes `config.xml` et les secrets ne sont **jamais commités** —
  seuls les SHA-256 sont consignés dans les métadonnées. Voir `.gitignore`.
- Les résultats bruts sont append-only : corriger un run = créer un nouvel
  `<run-id>`, jamais éditer l'ancien.
