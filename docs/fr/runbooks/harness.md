# Procédure — Harnais M4 (porte d'état stable, injecteur de panne, preuves)

Le harnais exécute les expériences depuis un état vérifié et reproductible. Il
est en lecture seule, sauf pour les actions de panne explicites
`inject_fault.sh --apply` et la publication d'un nouveau run par
`collect_evidence.sh`.

## Prérequis

- Clés SSH non interactives installées sur les deux pare-feux (`infra/ansible` :
  `playbooks/harness-ssh-key.yml`, #18) ; `ssh -o BatchMode=yes admin@10.10.20.252 hostname`
  et `.253` doivent renvoyer `fw1.lab.local` / `fw2.lab.local` sans mot de passe.
- Point de paire `services-ready` restauré sur les **deux** nœuds (CE 2.9.2,
  Kea HA/DNS/NAT VIP WAN + clé harness), avec fw1 MASTER / fw2 BACKUP.
- Outils hôte : `virsh`, `docker`, `ssh`, `ping` ; aucun root/sudo n'est requis
  pour le harnais (les liens de panne passent par libvirt `domif-setlink`, pas
  par `ip link` de l'hôte).

## Porte d'état stable (avant chaque run)

```bash
harness/check_steady_state.sh
```

Contrôles (tous doivent passer ; code 0 sain, 1 pas prêt, 2 usage/outillage) :
domaines fw1/fw2 en marche ; FW1 MASTER / FW2 BACKUP sur les deux VIP CARP
(WAN vhid2, LAN vhid1 ; échec sur INIT/double-MASTER) ; Creator IDs pfsync 1 et
2, `syncdev: vtnet2`, `syncpeer` croisés, `syncok: 1` des deux côtés ; Kea
DHCPv4 actif avec écouteur TCP 8765 et session HA établie des deux côtés ; et
fenêtre de ping propre vers la VIP LAN `10.10.20.254` (par défaut 20 pings à
1 s, 0 % de perte). `STEADY_STATE_PING_COUNT`/`_INTERVAL`/`_TIMEOUT`
surchargent la fenêtre pour les tests. `STEADY_STATE_PFSYNC=off` correspond à
la cellule E04 avec pfsync désactivé : les deux contrôles Creator-ID pfsync
et syncdev pfsync0 sont remplacés par la vérification que
`hasync/pfsyncenabled` est absent et que `pfsync0` n'a pas de `syncdev` actif
(les rôles CARP, Kea HA, le ping VIP et tous les autres contrôles restent
inchangés). Run réel du 2026-12-17 : 17 lignes PASS, 19,8 s.

## Cellule d'ablation E04 (pfsync désactivé)

La cellule OFF d'E04 restaure le snapshot dérivé `services-ready-pfsync-off`
(créé le 2026-12-18 depuis `services-ready` avec `e04-pfsync-off.yml` ; ne
jamais le recréer sur place) et lance la porte avec
`STEADY_STATE_PFSYNC=off harness/check_steady_state.sh` (vérifiée au démarrage
17/17 PASS : configuration pfsync désactivée et `pfsync0` sans `syncdev`).
Le point de terminaison de trafic optionnel est géré par
`harness/e04-server.sh start|stop|status` : `lab-e04-server` sur lab-cloud à
10.10.10.102, sshd à clé uniquement + iperf3, clé publique de l'hôte montée en
lecture seule (aucun secret dans l'image ni dans le dépôt) ; le redémarrer à
chaque run.

## Injection de panne (E02/E03/E05)

Sûr par défaut : sans `--apply` il affiche l'action prévue et ne modifie rien.
`--apply` exige `LAB_CONFIRM=YES` :

```bash
harness/inject_fault.sh <action>                 # dry-run
LAB_CONFIRM=YES harness/inject_fault.sh --apply <action>
```

| Action | Effet |
|---|---|
| `planned-fw1` | maintenance CARP persistante sur FW1 (`pfSsh.php playback enablecarpmaint`) — bascule planifiée E02 ; restaurer avec `ssh admin@10.10.20.252 '/usr/local/sbin/pfSsh.php playback disablecarpmaint'` |
| `poweroff-fw1` | `virsh destroy fw1` — panne non planifiée E03/E04 |
| `fw1-lan-down`, `fw1-wan-down`, `fw1-sync-down` | libvirt `domif-setlink fw1 <MAC> down` (arrachage câble sur la vNIC LAN/WAN/SYNC) — E05 |
| `fw1-up` | démarre FW1 s'il est éteint, puis `domif-setlink` up sur les trois vNIC (restauration) |

Testés en réel le 2026-12-17 : `planned-fw1` a déplacé CARP vers FW2 et
`disablecarpmaint` a rétabli FW1 MASTER ; `poweroff-fw1` a déplacé les deux
VIP vers FW2, `fw1-up` a redémarré FW1 et CARP a reconvergé (FW1 MASTER /
FW2 BACKUP) ; `fw1-lan-down`, `fw1-wan-down` et `fw1-sync-down` ont coupé le
lien/la session concernés et `fw1-up` a rétabli les liens (matrice 26/26 PASS
après restauration). Après toute action de panne, relancer
`harness/check_steady_state.sh` ; laisser ~20–30 s après un démarrage de FW1
pour que CARP converge. Avant un run, restaurer `services-ready` sur les deux
nœuds (voir `snapshot-restore.md`).

## Collecte de preuves

`harness/collect_evidence.sh` publie un répertoire de run immuable sous
`results/raw/<run-id>/` à partir d'un nouvel identifiant horodaté et des
fichiers d'artefacts fournis (schéma : `docs/fr/06-evidence-policy.md`) :

```bash
HYPOTHESIS=H1 OPERATOR=... PFSENSE_VERSION='pfSense CE 2.9.2-RELEASE' \
  CONFIG_SHA256_FW1=<64-hex> CONFIG_SHA256_FW2=<64-hex> \
  SNAPSHOT=services-ready NOTES='...' \
  harness/collect_evidence.sh E01 20261217T120000Z-e01-r01 \
  <artifact> [artifact...]
```

Les variables optionnelles `FAULT=<cellule>` (E05 : `lan-down`, `wan-down`,
`sync-down`) et `CARP_PROFILE=<A|B|C>` (E08) ajoutent les champs optionnels
correspondants dans `metadata.json`. Il valide les métadonnées contre
`results/metadata.schema.json`, hache les copies mises en scène, refuse les
répertoires de run existants et publie atomiquement. Ne jamais modifier un run
existant : le remplacer par un nouveau run-id et référencer l'ancien.
