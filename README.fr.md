# Laboratoire haute disponibilité pfSense — Sujet 8

[English](README.md)

Laboratoire de recherche bilingue pour le **Sujet 8 : haute disponibilité
pfSense (CARP, pfsync, VIP, synchronisation de configuration XMLRPC)**.

## Le concept en une page

- Hyperviseur : **KVM/libvirt sur un hôte Linux** (écart par rapport à
  l'énoncé documenté dans `docs/fr/04-equivalence-matrix.md`).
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

**Phase 2 en cours — jalon M0 de remédiation.** La conception et la
documentation sont complètes ; l'hôte dispose de KVM/libvirt, Docker et
Ansible installés (installation unattended de pfSense CE 2.7.2 résolue), et
les configurations de base de FW1/FW2 sont installées sur leurs disques.
Après un redémarrage de l'hôte, les VM sont à l'arrêt et l'état éphémère des
ponts/NAT du labo ainsi que les scripts auxiliaires de `/tmp` ont été perdus ;
il n'existe encore ni snapshots, ni preuves, ni expériences. Le plan de
remédiation ordonné (issues #1–#27, portes G0–G7) est
[`docs/fr/05-remediation-plan.md`](docs/fr/05-remediation-plan.md) ; les
règles de preuve sont dans
[`docs/fr/06-evidence-policy.md`](docs/fr/06-evidence-policy.md). Faits hôte
vérifiés : [`docs/fr/00-host-inventory.md`](docs/fr/00-host-inventory.md).

Flux de travail : **piloté par les issues, PR uniquement** — `main` est
protégée et les fusions exigent les contrôles signalés, à commencer par
`make check`. Voir [`CONTRIBUTING.fr.md`](CONTRIBUTING.fr.md) et la politique
de preuve ci-dessus.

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
