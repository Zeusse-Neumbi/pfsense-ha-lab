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
| `stage-images.sh` | Copie les ISO stock/unattended depuis `infra/kvm/images/` vers `/var/lib/libvirt/images/`, crée les disques 12G `pfsense-ha-fw1/fw2.qcow2` s’ils manquent (sans jamais écraser), corrige la propriété `root:libvirt-qemu` et les modes. Vérification seule par défaut ; `--apply` exige `LAB_CONFIRM=YES` et root **et échoue si l’ISO unattended manque** (la construire d’abord — voir le flux ci-dessous). Une ISO de destination n’est jamais tronquée sur place : refus si elle est attachée à un domaine en marche/non éteint, sinon copie vers un fichier temporaire dans le même répertoire puis renommage atomique. Consolide `root-setup1/2/3.sh`. | `qemu-img` |
| `install_fw.py` | Pilote d’installation unattended : détruit/annule/redéfinit éventuellement un domaine depuis `../domain-<node>.xml` (avec `--force`, tout état sauf `shut off`), le démarre, s’attache à la console série via pexpect, répond au prompt `Console type` (`xterm`), et capture le journal tout en sondant l’allocation `virsh domblkinfo fwX vda` jusqu’à `--install-timeout`. Retourne 0 **seulement** si le prompt a été vu, si l’allocation a crû au-delà de `--allocation-threshold` et si une preuve console de redémarrage/progrès/EOF a été observée après le seuil (une erreur de capture inattendue fait aussi échouer). Le code 0 signifie que cette preuve de capture est complète — il ne prouve **pas** que l’invité installé a démarré ; l’étape GUI/`verify` suivante est le contrôle explicite de démarrage à froid requis. Timeout de prompt, EOF/sans croissance, ou timeout sans cette preuve donnent un code non nul. Chaque appel virsh a un timeout et les codes de destroy/undefine sont vérifiés. `--reuse-domain` ne fait que démarrer/capturer un domaine déjà défini. | `pexpect`, `virsh` sur `qemu:///system` (via `sg libvirt` par défaut ; `--without-sg` pour virsh direct), ISO unattended préparée (voir `../build-unattended-iso.sh`) |
| `make_base_config.py` | Génère les configs de base par nœud depuis un `config.xml` FW1 exporté (lancer d’abord `pfdownload.py`) : hostname `fw1`/`fw2`, domaine `lab.local`, WAN `10.10.10.11`/`.12` /24 via la passerelle `10.10.10.1` (blockpriv/blockbogons/dhcphostname retirés), LAN `10.10.20.252`/`.253` /24, OPT1=SYNC `172.16.20.1`/`.2` /30 activée, DNS `1.1.1.1`/`8.8.8.8`, passerelle par défaut `WAN_GW`, SSH activé. | — |
| `pfexport.py` | Sonde de diagnostic (le script d’exploration retrouvé) : se connecte à une GUI et liste les noms de champs/statuts du formulaire `diag_backup.php`. Échoue (code non nul) si le POST de login échoue ou si la page de backup montre encore le formulaire de login (`usernamefld`). Sert à déboguer les noms de champs dont dépendent `pfdownload.py`/`pfrestore.py`. N’affiche pas les jetons CSRF ; dumps HTML seulement avec `--save-html-dir`. | `requests` |
| `pfdownload.py` | Télécharge le `config.xml` depuis la GUI d’un nœud (`diag_backup.php` → « Download configuration as XML »), l’enregistre hors du dépôt en mode `0600` dès la création, et affiche son SHA-256. | `requests` |
| `pfrestore.py` | Restaure une config sur un nœud via l’envoi multipart GUI (`conffile`). Un HTTP < 400 seul ne suffit **pas** (les pages d’erreur pfSense renvoient 200) : la réponse doit contenir un succès explicite sans formulation d’erreur, ou l’avis de redémarrage d’une restauration complète (« The firewall configuration has been changed. » / « The firewall is now rebooting. »), qui vaut succès **sans** téléchargement de vérification pendant le redémarrage du nœud ; ou — si ambigu autrement (défaut `--verify-download`) — un config re-téléchargé doit correspondre canoniquement aux octets exacts envoyés par cette invocation (capturés avant le POST), hors `<rrddata>`/`<sshdata>` régénérés au niveau racine (retirés à la restauration / ajoutés au téléchargement) ; cette relecture transfère la configuration complète du nœud, elle ne tourne donc que sur **HTTPS à TLS vérifié** (`--ca-file`, ou un bundle d'environnement `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` validé, avec une URL de base `https://` ; les redirections de relecture ne sont suivies que si elles restent sur cette origine HTTPS, les redirections inter-origines ou dégradées sont refusées), et une réponse ambiguë échoue sinon sans aucun téléchargement. Les cas ambigu/timeout retournent un code non nul (`--no-verify-download` désactive le repli, et alors l’ambigu échoue toujours) ; un refus n’annule pas un envoi éventuellement déjà appliqué par le nœud — établir l’état actuel du nœud avant de réessayer ou de redémarrer. L’argument config doit être **hors du dépôt** (contrôlé). Redémarrer ensuite le nœud (`virsh -c qemu:///system reboot fwX`) si la GUI le demande. | `requests` |
| `pfssh.py` | Exécute une commande sur un nœud via SSH et sort avec le statut distant. Délai commande par défaut 600 s (relevé en session pour les `pkg` lents) ; les clés hôte sont vérifiées contre `~/.ssh/known_hosts` sauf si `--auto-add-host-key` (TOFU labo) est passé. | `paramiko` |

## Flux type (15 déc., reconstruit)

Exécuter chaque helper Python avec **`/usr/bin/python3`** (son shebang) :
sur cet hôte, un `python3` nu peut résoudre vers
`/opt/SageMath/bin/python3`, sans les `requests`/`paramiko`/`pexpect`
apt installés que voit `/usr/bin/python3`
(`sudo apt install python3-requests python3-paramiko python3-pexpect`).

```bash
# 0. Construire l’ISO unattended AVANT la préparation (stage-images.sh
#    --apply échoue, code non nul, si elle manque), puis préparer
#    médias/disques en root (d’abord en vérification). Éteindre fw1/fw2
#    d’abord si une ISO est attachée.
infra/kvm/build-unattended-iso.sh          # écrit infra/kvm/images/*unattended.iso
infra/kvm/provision/stage-images.sh
LAB_CONFIRM=YES sudo infra/kvm/provision/stage-images.sh --apply

# 1. Installer les deux nœuds depuis l’ISO unattended (console série).
#    Code 0 signifie : prompt vu + croissance d’allocation + preuve
#    console redémarrage/progrès/EOF après le seuil. Il ne prouve PAS
#    que l’invité a démarré — l’export GUI de l’étape 2 sur l’invité
#    fraîchement démarré est le contrôle de démarrage requis.
/usr/bin/python3 infra/kvm/provision/install_fw.py fw1 --force
/usr/bin/python3 infra/kvm/provision/install_fw.py fw2 --force

# 2. Après le premier démarrage, exporter la config fraîche de FW1 et dériver les configs de base
export PFSENSE_PASSWORD='...'              # ne jamais le committer ; voir ci-dessous
/usr/bin/python3 infra/kvm/provision/pfdownload.py https://10.10.20.252
/usr/bin/python3 infra/kvm/provision/make_base_config.py \
    ~/.local/share/pfsense-ha-lab/configs/10.10.20.252-config.xml

# 3. Restaurer chaque config de base sur son nœud, puis le redémarrer.
#    Le succès exige une formulation explicite succès/sans-erreur,
#    l’avis de redémarrage d’une restauration complète (aucun
#    téléchargement pendant le redémarrage), ou un téléchargement de
#    vérification concordant des octets envoyés (hors <rrddata>/
#    <sshdata> régénérés ; relecture seulement sur HTTPS à TLS vérifié
#    via --ca-file ou un bundle d'environnement REQUESTS_CA_BUNDLE/
#    CURL_CA_BUNDLE validé) — voir la ligne pfrestore.py ci-dessus.
/usr/bin/python3 infra/kvm/provision/pfrestore.py https://10.10.20.252 \
    ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
/usr/bin/python3 infra/kvm/provision/pfrestore.py https://10.10.20.253 \
    ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml
sg libvirt -c "virsh -c qemu:///system reboot fw1"   # et fw2, si demandé

# 4. Premier contact SSH : amorcer known_hosts (pfssh vérifie par défaut,
#    RejectPolicy), ou utiliser une fois le flag TOFU explicite :
ssh-keyscan -H 10.10.20.252 >> ~/.ssh/known_hosts
ssh-keyscan -H 10.10.20.253 >> ~/.ssh/known_hosts
#    ...ou, pour ce tout premier contact labo seulement :
/usr/bin/python3 infra/kvm/provision/pfssh.py --auto-add-host-key 10.10.20.252 "ping -c2 -W2 172.16.20.2"

# 5. Vérifier via SSH, p. ex. la joignabilité SYNC (172.16.20.1 <-> .2)
/usr/bin/python3 infra/kvm/provision/pfssh.py 10.10.20.252 "ping -c2 -W2 172.16.20.2"
```

Note premier contact : `pfssh.py` (et `golden.py verify`) utilisent
RejectPolicy par défaut, donc un nœud fraîchement installé dont la clé
n’est pas encore dans `~/.ssh/known_hosts` échoue explicitement.
Amorcer la clé avec `ssh-keyscan` (ci-dessus), se connecter une fois
avec OpenSSH, ou passer le flag explicite `--auto-add-host-key` pour
ce premier contact — jamais silencieusement.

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
  dans le dépôt. `pfrestore.py` **refuse** de même un argument config
  (et un `--response-html`) dans le dépôt. Les fichiers secrets sont
  créés en mode `0600` dès le départ (`os.open` + `fchmod` avant
  l’écriture, parents `0700`) — aucune fenêtre permissive. Ce sont des
  fichiers en clair, protégés localement par ces modes (ils ne sont pas
  chiffrés). Seuls les SHA-256 des configs appartiennent aux métadata
  de run.
- **TLS :** les GUI pfSense utilisent des certificats auto-signés.
  Les scripts désactivent la vérification par défaut (avec un
  avertissement explicite) pour le labo ; passer `--ca-file <bundle>`
  pour vérifier à la place. `pfrestore.py` transmet le bundle
  sélectionné comme `verify` par requête sur chaque requête
  (connexion, envoi et relecture) : un `--ca-file` explicite l'emporte
  et peut être un fichier bundle de CA lisible ou un répertoire de CA
  lisible (Requests traite un `verify` répertoire comme un répertoire
  de CA/capath) ; lorsqu'il est omis, un bundle d'environnement
  `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` validé (fichier ou répertoire
  existant et lisible, `REQUESTS_CA_BUNDLE` d'abord) est utilisé au lieu d'être
  silencieusement ignoré — un bundle invalide est rejeté avant toute
  requête privilégiée — et ce n'est que lorsque ni le flag ni
  l'environnement ne fournit de bundle que l'ancien comportement non
  vérifié (avertissement explicite) s'applique.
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
