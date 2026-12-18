# Script vidéo — Laboratoire HA pfSense, Sujet 8 (FR)

Vidéo commentée de 3 minutes pour la remise finale. Ce fichier n'est que le
script et le storyboard ; l'équipe enregistre la vidéo plus tard. Jumeau
anglais : [`docs/en/runbooks/video-script.md`](../../en/runbooks/video-script.md).

| Champ | Valeur |
|---|---|
| Titre | Sujet 8 — Haute disponibilité pfSense : basculement mesurable avec CARP, pfsync et VIP |
| Durée | 3 min max ; ce script dure 2:55 (175 s), soit 5 s de marge |
| Public | Enseignant et camarades ; suppose un vocabulaire de base en pare-feu, NAT et DHCP |
| Équipe (nom — matricule) | [Nom(s) du/des membre(s) — matricule(s)] |
| URL de la vidéo | [TODO : URL] |
| Date d'enregistrement | [TODO : AAAA-MM-JJ] |
| Langue | Narration française (sous-titres FR) |
| Base de preuves | `report/main.fr.md` §5, `results/raw/<run-id>/`, `report/figures/` |

## Chronologie (175 s)

| # | Timecode | Durée | Segment |
|---|---|---|---|
| 1 | 0:00–0:18 | 18 s | Problème et question de recherche |
| 2 | 0:18–0:36 | 18 s | Architecture et plan d'adressage |
| 3 | 0:36–1:02 | 26 s | Harnais et discipline de preuve ; base E01 |
| 4 | 1:02–1:28 | 26 s | Basculement planifié vs non planifié (E02/E03) |
| 5 | 1:28–1:45 | 17 s | Basculement avec état : ablation de pfsync (E04) |
| 6 | 1:45–2:06 | 21 s | Asymétrie de localisation de panne (E05) |
| 7 | 2:06–2:28 | 22 s | HA DHCP (E06) et port-forward sur la VIP WAN (E07) |
| 8 | 2:28–2:43 | 15 s | Sensibilité temporelle CARP (E08) |
| 9 | 2:43–2:55 | 12 s | Conclusion et limites |

## 1 · 0:00–0:18 (18 s) — Problème et question de recherche

**À l'écran :** carton de titre : cours, Sujet 8, emplacement d'équipe, nom du
lab. Puis la question de recherche citée depuis `report/main.fr.md` §1.2.

**Narration (parlé) :**

> Un pare-feu unique est un point unique de panne. Notre question : un cluster
> pfSense à deux nœuds sur un hôte KVM modeste peut-il offrir un basculement
> avec état et mesurable, en maintenance planifiée, coupure électrique et panne
> de lien ? Voici notre laboratoire du Sujet 8, construit et documenté.

**Commande live optionnelle :** aucune.

## 2 · 0:18–0:36 (18 s) — Architecture et plan d'adressage

**À l'écran :** les tableaux de topologie §4.1 et de plan d'adressage §4.2 de
`report/main.fr.md` ; surligner les deux VIP et le pont SYNC isolé.

**Narration (parlé) :**

> Deux nœuds pfSense, FW1 et FW2, sur trois ponts : cloud, LAN, SYNC isolé. La
> VIP LAN 10.10.20.254, VHID 1, est passerelle et DNS ; la VIP WAN
> 10.10.10.254, VHID 2, porte le NAT sortant. pfsync réplique l'état, XMLRPC la
> configuration, Kea HA passe par TCP 8765.

**Commande live optionnelle :** aucune ; montrer les tableaux du rapport.

## 3 · 0:36–1:02 (26 s) — Harnais et discipline de preuve ; base E01

**À l'écran :** terminal avec la porte d'état stable, puis un répertoire de run,
puis `report/figures/e01_sync_latency.png`.

**Narration (parlé) :**

> Chaque run part d'un snapshot restauré et d'une porte d'état stable en
> lecture seule : dix-sept contrôles sur les rôles CARP, les pairs pfsync, Kea
> HA et une fenêtre de ping propre. Les pannes sont à variable unique ; les
> preuves sont append-only avec métadonnées et hachages SHA-256 par run :
> chaque chiffre est traçable. Base E01 : synchro d'alias XMLRPC, médiane
> 1,609 s en création, 1,509 s en suppression, sous la limite de 10 s.

**Commande live optionnelle (lecture seule) :**

```bash
harness/check_steady_state.sh
ls results/raw/20261217T123100Z-e01-r01/
cat results/raw/20261217T123100Z-e01-r01/run-summary.txt
```

## 4 · 1:02–1:28 (26 s) — Basculement planifié vs non planifié (E02/E03)

**À l'écran :** `report/figures/e02_failover_outage.png`, puis
`report/figures/e03_failover_outage.png` ; bandeau bas avec les plages de
run-ids `20261217T125547Z-e02-r01 … 20261217T130314Z-e02-r10` et
`20261217T130754Z-e03-r01 … 20261217T132159Z-e03-r10`.

**Narration (parlé) :**

> E02, maintenance CARP : aucune perte de ping à 0,2 s d'échantillonnage,
> reprise médiane 1,093 s. E03, coupure d'alimentation : interruption médiane
> 2,920 s sur la VIP LAN, 3,025 s sur la WAN, car le secours doit rater des
> annonces ; le retour ne perd aucun ping. Reprise en 3,066 s, et FW1 met
> 41,452 s du démarrage à MASTER : coût de redémarrage, pas d'interruption du
> plan de données. H1 tient.

**Commande live optionnelle (lecture seule) :**

```bash
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/figures
```

## 5 · 1:28–1:45 (17 s) — Basculement avec état : ablation de pfsync (E04)

**À l'écran :** `run-summary.txt` ON/OFF ou un extrait de `state-table.txt`
(aucune figure E04 n'est encore commitée) ; bandeau bas avec ON
`20261218T002418Z-e04-r01 … -r05` et OFF `20261218T004335Z-e04-r03 … -r05`,
`20261218T005659Z-e04-r01 … -r02`.

**Narration (parlé) :**

> E04 désactive pfsync par ablation. Activé : SSH et un flux iperf3 de 60 s
> survivent à l'extinction cinq fois sur cinq, avec dix états correspondants
> sur FW2. Désactivé : les deux cassent cinq fois sur cinq, zéro état. La VIP
> bascule quand même : pfsync est ce qui préserve les sessions.

**Commande live optionnelle (lecture seule) :**

```bash
cat results/raw/20261218T002418Z-e04-r01/run-summary.txt   # pfsync ON
cat results/raw/20261218T004335Z-e04-r03/run-summary.txt   # pfsync OFF
```

## 6 · 1:45–2:06 (21 s) — Asymétrie de localisation de panne (E05)

**À l'écran :** `report/figures/e05_link_loss.png` ; bandeau bas avec les trois
cellules et les run-ids (`20261217T132500Z-e05-r01 … -r05` LAN,
`20261217T133741Z-e05-r01 … -r05` WAN, `20261217T135236Z-e05-r01 … -r05` SYNC).

**Narration (parlé) :**

> E05 coupe un lien à la fois. LAN-down : les deux VIP suivent, demotion 240,
> interruption 3,127 s. WAN-down : seule la VIP WAN suit, demotion 0,
> interruption 2,712 s : H4 est infirmée pour WAN. SYNC-down : aucune VIP ne
> bouge, réplication figée, résorbée à la sauvegarde suivante ; un run a laissé
> syncok à 0 après la reprise.

**Commande live optionnelle (lecture seule) :**

```bash
cat results/raw/20261217T133741Z-e05-r01/run-summary.txt   # WAN-down
cat results/raw/20261217T135236Z-e05-r01/run-summary.txt   # SYNC-down
```

## 7 · 2:06–2:28 (22 s) — HA DHCP (E06) et port-forward sur la VIP WAN (E07)

**À l'écran :** les figures commitées `report/figures/e06_dhcp_failover.png` et
`report/figures/e07_wan_vip_forward.png`, ou les fichiers `run-summary.txt`.
Bandeau bas : `20261217T141337Z-e06-r01 … -r05`
(contrôle), `20261217T142134Z-e06-r01 … -r05` (panne),
`20261217T171511Z-e07-r01 … -r05` (VIP), `20261217T173216Z-e07-r06` et
`20261217T182812Z-e07-r07` (témoin négatif ; r07 depuis un snapshot documenté,
cadence 1 s, remplace r06).

**Narration (parlé) :**

> FW1 allumé, Kea accorde un bail en 0,575 s ; FW1 éteint, partner-down
> domine : médiane 62,253 s, 61,058 à 63,092 s, soit le max-response-delay de
> 60 s, et FW2 sert un bail VIP. E07 : l'URL VIP survit au basculement,
> interruption HTTP médiane 3,155 s ; liée à l'IP WAN physique, le témoin
> supersédant (r07) échoue sur les 21 requêtes de la fenêtre d'arrêt, FW1
> éteint.

**Commande live optionnelle (lecture seule) :**

```bash
cat results/raw/20261217T142134Z-e06-r01/run-summary.txt
cat results/raw/20261217T171511Z-e07-r01/run-summary.txt
cat results/raw/20261217T182812Z-e07-r07/run-summary.txt
```

## 8 · 2:28–2:43 (15 s) — Sensibilité temporelle CARP (E08)

**À l'écran :** figure commitée `report/figures/e08_carp_timing.png` ; bandeau bas :
profils A/B/C, n=10/10/5, `20261217T174409Z-e08-r01 …`,
`20261217T180140Z-e08-r01 …`, `20261217T181954Z-e08-r01 …`.

**Narration (parlé) :**

> E08 varie CARP. A, advbase 1 : 2,817 s. B, advbase 2 : 5,207 s, fois 1,85,
> battements de 0,967 à 0,500 par seconde. C, skew 100 : 3,336 s, reprise
> 3,400 s, espacement des annonces 1,399 s.

**Commande live optionnelle (lecture seule) :**

```bash
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/figures --experiment E08
```

## 9 · 2:43–2:55 (12 s) — Conclusion et limites

**À l'écran :** carton de fin avec l'URL du rapport, l'emplacement d'équipe et
les mots « H1 soutenue · H2 soutenue · H4 partielle ».

**Narration (parlé) :**

> H1 soutenue, H2 soutenue : pfsync a préservé les sessions lors du
> basculement, CARP seul non. H4 partielle. Limites : un hôte, granularité
> 0,2 s, satellites en conteneurs. Chaque chiffre est traçable.

**Commande live optionnelle :** aucune.

## Liste de contrôle d'enregistrement

- **Plafond de 3 minutes :** le script finit à 2:55 ; répéter avec un
  chronomètre. En cas de dépassement, couper une phrase, jamais un chiffre ni
  un run-id.
- **Figures :** montrer les figures commitées dans `report/figures/`
  (`e01`–`e08`) ; E04 n'a pas encore de figure commitée, montrer ses
  `run-summary.txt` ON/OFF (ou générer `e04_pfsync_ablation.png` avec
  l'analyseur) ; ne pas redessiner les chiffres à la main.
- **Run-ids de preuve à l'écran :** afficher les plages de run-ids en bandeau
  bas pour chaque expérience ; les chiffres parlés doivent correspondre à
  `report/main.fr.md` §5.
- **Aucun secret :** ne jamais montrer `config.xml`, les mots de passe console
  ou SSH, les clés privées ou les jetons ; les hachages de `metadata.json` sont
  acceptables.
- **Sous-titres/langue :** narration française avec sous-titres FR ; le jumeau
  anglais est enregistré ou sous-titré en anglais avec les mêmes indices
  visuels et les mêmes chiffres (le rapport EN utilise le point décimal).
- **Lier la vidéo :** renseigner `Vidéo (3 min max)` dans le tableau de
  métadonnées de `report/main.fr.md` et `report/main.en.md` avec l'URL finale.
- **Emplacements à remplir avant l'enregistrement :** noms/matricules des
  membres, date d'enregistrement, URL de la vidéo, validation de l'enseignant.
