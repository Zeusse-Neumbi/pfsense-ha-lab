# infra/kvm/provision — Auxiliaires de provisionnement pfSense

[English](README.en.md)

Helpers Python (plus un script shell de préparation) utilisés pour
installer FW1/FW2 et y transférer les configurations de base. Ce sont
des **outils d’opérateur, hors `make check`** : ils parlent à libvirt
(`virsh -c qemu:///system`) et aux GUI/SSH pfSense sur le LAN
(`10.10.20.252` / `10.10.20.253`) ; ils ne sont donc utiles que sur
l’hôte du labo, ponts et VM démarrés. Chaque script expose `--help`
avec sa liste complète d’options ; les exemples ci-dessous sont la
forme courte.

## Provenance

Ces scripts ont été reconstruits en déc. 2026 à partir des journaux
de session des 14–15 déc., après la perte des originaux — écrits sous
`/tmp/opencode/` — lors du redémarrage hôte du 2026-12-15 (voir
`docs/fr/03-build-log.md`). Le comportement retrouvé est préservé
(pilotage de l’installation par console série, flux GUI login/CSRF,
dérivation des configs de base, SSH mono-commande) ; le nettoyage n’a
touché que la sûreté et l’hygiène : interfaces argparse, timeouts et
codes de sortie, gestion du TLS auto-signé, aucun secret codé en dur,
et sorties config/backup par défaut **hors du dépôt**.

Les fichiers retrouvés qui étaient des diagnostics jetables ou des
précurseurs (`diag*.py`, `drive*.py`, `cap_serial.py`,
`drive_serial.py`, `sendkeys.py`, `root-diag.sh`) n’ont volontairement
**pas** été reconstruits. Les étapes ponctuelles de préparation
d’images `root-setup1/2/3.sh` ont été consolidées dans
`stage-images.sh` ci-dessous ; son mode `--apply` ne recrée jamais un
disque existant (l’original setup3 effaçait le disque de fw1 sans
condition).

## Scripts

| Script | Rôle | Dépendances |
|---|---|---|
| `stage-images.sh` | Copie les ISO stock/unattended depuis `infra/kvm/images/` vers `/var/lib/libvirt/images/`, crée les disques 12G `pfsense-ha-fw1/fw2.qcow2` s’ils manquent (sans jamais écraser), corrige la propriété `root:libvirt-qemu` et les modes. Vérification seule par défaut ; `--apply` exige `LAB_CONFIRM=YES` et root. Consolide `root-setup1/2/3.sh`. | `qemu-img` |
| `install_fw.py` | Pilote d’installation unattended : détruit/annule/redéfinit éventuellement un domaine depuis `../domain-<node>.xml` (avec `--force`), le démarre, s’attache à la console série via pexpect, répond au prompt `Console type` (`xterm`), et capture le journal tout en sondant l’allocation `virsh domblkinfo fwX vda` jusqu’à `--install-timeout`. `--reuse-domain` ne fait que démarrer/capturer un domaine déjà défini. | `pexpect`, `virsh` sur `qemu:///system` (via `sg libvirt` par défaut ; `--without-sg` pour virsh direct), ISO unattended préparée (voir `../build-unattended-iso.sh`) |
| `make_base_config.py` | Génère les configs de base par nœud depuis un `config.xml` FW1 exporté (lancer d’abord `pfdownload.py`) : hostname `fw1`/`fw2`, domaine `lab.local`, WAN `10.10.10.11`/`.12` /24 via la passerelle `10.10.10.1` (blockpriv/blockbogons/dhcphostname retirés), LAN `10.10.20.252`/`.253` /24, OPT1=SYNC `172.16.20.1`/`.2` /30 activée, DNS `1.1.1.1`/`8.8.8.8`, passerelle par défaut `WAN_GW`, SSH activé. | — |
| `pfexport.py` | Sonde de diagnostic (le script d’exploration retrouvé) : se connecte à une GUI et liste les noms de champs/statuts du formulaire `diag_backup.php`. Sert à déboguer les noms de champs dont dépendent `pfdownload.py`/`pfrestore.py`. N’affiche pas les jetons CSRF ; dumps HTML seulement avec `--save-html-dir`. | `requests` |
| `pfdownload.py` | Télécharge le `config.xml` depuis la GUI d’un nœud (`diag_backup.php` → « Download configuration as XML »), l’enregistre hors du dépôt en mode `0600`, et affiche son SHA-256. | `requests` |
| `pfrestore.py` | Restaure une config sur un nœud via l’envoi multipart GUI (`conffile`, octets exacts envoyés capturés d’abord). Un HTTP < 400 seul ne suffit pas : un succès explicite sans formulation d’erreur (« could not be restored » est une erreur), ou l’avis de redémarrage complet, vaut succès ; une réponse ambiguë exige un téléchargement de vérification concordant canoniquement (hors `<rrddata>`/`<sshdata>` régénérés), uniquement sur HTTPS à TLS vérifié et avec des redirections même origine HTTPS seulement (envoi inclus ; refus des redirections inter-origines/dégradées). TLS : un `--ca-file` explicite (fichier ou répertoire) l’emporte sur un bundle d’environnement `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` validé (fichier ou répertoire ; env invalide rejeté), passé en `verify` par requête. `--response-html` est écrit en mode `0600`. Redémarrer ensuite le nœud (`virsh -c qemu:///system reboot fwX`) si la GUI le demande. | `requests` |
| `pfssh.py` | Exécute une commande sur un nœud via SSH et sort avec le statut distant. Délai commande par défaut 600 s (relevé en session pour les `pkg` lents) ; les clés hôte sont vérifiées contre `~/.ssh/known_hosts` sauf si `--auto-add-host-key` (TOFU labo) est passé. | `paramiko` |

Note de durcissement : exécuter les helpers Python avec `/usr/bin/python3` (leur shebang ; un `python3` nu peut ne pas voir les paquets apt `requests`/`paramiko`/`pexpect`). `pfssh.py` draine stdout/stderr en concurrence, ferme le canal sur Ctrl-C et ne crée un `known_hosts` manquant que sous le flag TOFU explicite `--auto-add-host-key` ; `install_fw.py` ne retourne 0 que sur prompt + croissance d’allocation + preuve redémarrage/progrès/EOF après le seuil (non une preuve de démarrage de l’invité — vérifier quand même le démarrage à froid) ; en vérification, `stage-images.sh` ne crée rien, et `--apply` (qui exige l’ISO unattended) prépare les ISO via un fichier temporaire du même répertoire, nettoyé par trap et renommé atomiquement ; `pfdownload.py`/`pfexport.py` passent la vérification CA par requête (`--ca-file` l’emporte sur un bundle `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` validé) et écrivent les secrets en mode `0600` via `_pfcommon.write_private` (aussi utilisé par `make_base_config.py`).

## Flux type (15 déc., reconstruit)

```bash
# 0. Côté hôte (root) : préparer médias/disques — d’abord en vérification
infra/kvm/provision/stage-images.sh
LAB_CONFIRM=YES sudo infra/kvm/provision/stage-images.sh --apply
infra/kvm/build-unattended-iso.sh          # si l’ISO unattended est périmée

# 1. Installer les deux nœuds depuis l’ISO unattended (console série)
python3 infra/kvm/provision/install_fw.py fw1 --force
python3 infra/kvm/provision/install_fw.py fw2 --force

# 2. Après le premier démarrage, exporter la config fraîche de FW1 et dériver les configs de base
export PFSENSE_PASSWORD='...'              # ne jamais le committer ; voir ci-dessous
python3 infra/kvm/provision/pfdownload.py https://10.10.20.252
python3 infra/kvm/provision/make_base_config.py \
    ~/.local/share/pfsense-ha-lab/configs/10.10.20.252-config.xml

# 3. Restaurer chaque config de base sur son nœud, puis le redémarrer
python3 infra/kvm/provision/pfrestore.py https://10.10.20.252 \
    ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
python3 infra/kvm/provision/pfrestore.py https://10.10.20.253 \
    ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml
sg libvirt -c "virsh -c qemu:///system reboot fw1"   # et fw2, si demandé

# 4. Vérifier via SSH, p. ex. la joignabilité SYNC (172.16.20.1 <-> .2)
python3 infra/kvm/provision/pfssh.py 10.10.20.252 "ping -c2 -W2 172.16.20.2"
```

## Politique de secrets (à ne pas affaiblir)

- **Aucun mot de passe dans ce dépôt.** Les scripts GUI/SSH lisent
  l’utilisateur depuis `PFSENSE_USER` (défaut `admin`) et le mot de
  passe depuis `PFSENSE_PASSWORD` ; si la variable est absente et
  stdin est un TTY, ils le demandent via `getpass`, et en
  non-interactif sans la variable ils sortent en erreur.
  `install_fw.py` et `make_base_config.py` n’ont besoin d’aucun mot
  de passe. Il n’y a volontairement aucun flag `--password` copiable
  dans l’historique shell.
- **`config.xml` n’est jamais commité.** `pfdownload.py` et
  `make_base_config.py` écrivent par défaut sous
  `~/.local/share/pfsense-ha-lab/configs/` (en respectant
  `XDG_DATA_HOME`), mode `0600`, et refusent tout chemin de sortie
  dans le dépôt. `pfrestore.py` attend de même son entrée hors du
  dépôt. Seuls les SHA-256 des configs appartiennent aux métadata
  de run.
- **TLS :** les GUI pfSense utilisent des certificats auto-signés.
  Les scripts désactivent la vérification par défaut (avec un
  avertissement explicite) pour le labo ; passer `--ca-file <bundle>`
  pour vérifier à la place.
- **Clés hôte SSH :** `pfssh.py` vérifie les clés par défaut ; le
  raccourci TOFU `--auto-add-host-key` est réservé au premier contact
  avec un nœud de labo fraîchement installé.

## Limites connues (toujours ouvertes)

- **Chemin NAT/Internet non résolu (#13) :** la masquerade/le FORWARD
  hôte du segment cloud ne ramenait pas les réponses ; un nœud ne
  peut donc pas forcément joindre DNS/les miroirs de paquets via sa
  passerelle WAN (`10.10.10.1`). Tout ce qui en dépend — y compris un
  premier `pfdownload.py` contre un nœud dont le côté LAN est levé
  mais pas le WAN — exige d’abord la reprise hôte #9–#12.
- **Prérequis paquet sudo (#14) :** `pkg install -y
  pfSense-pkg-sudo` a été tenté sur FW1 via `pfssh.py` et a échoué
  faute de DNS/Internet (erreur SRV) — il dépend de #13. D’ici là,
  exécuter les commandes distantes en utilisateur `admin` via SSH
  comme le font ces scripts, sans sudo.
- Le pilote d’installation série suppose les modèles de domaine
  actuels : q35, disque virtio `vda` épinglé au slot 7 du bus 0, NIC
  virtio sur les slots 4/5/6 (WAN/LAN/SYNC), ISO unattended sur le
  CD-ROM SATA. Changer les modèles impose de changer
  `--disk-device` et les XML ensemble.
