# infra/ansible — Réconciliation pfSense (Phase 8)

[English](README.en.md)

Objectif : garder la configuration HA construite via l'interface
reproductible en code avec la collection communautaire
**`pfsensible.core`**. L'interface reste canonique pour l'apprentissage et
les captures ; le playbook est en lecture seule et doit rapporter
**zéro changement** par rapport à elle.

Vérifié les 2026-12-16/17 contre la paire en production (pfSense CE 2.7.2,
puis mise à niveau vers CE 2.9.2) : ansible-core 2.22.1, pfsensible.core
0.8.0, sudo 1.9.17p2, pfSense-pkg-sudo 0.3_4.

| Fichier | Rôle |
|---|---|
| `requirements.yml` | Déclare `pfsensible.core`, épinglé à `0.8.0` vérifié (`ansible-galaxy collection install -r requirements.yml`) |
| `ansible.cfg` | `inventory.ini` par défaut, chemins de collections local + utilisateur, vérification stricte des clés hôtes (`known_hosts` doit être pré-rempli) |
| `inventory.example.ini` | Exemple, **non secret** : copier vers `inventory.ini` (ignoré par Git) ; fw1/fw2 (`10.10.20.252/.253`), SSH en `admin`, interpréteur, IP et sous-réseaux WAN/LAN/SYNC attendus |
| `playbooks/check-ha.yml` | Lecture seule : assertions de configuration de base + prérequis sudo ; chaque tâche rapporte `changed=0` |
| `playbooks/ha-sync.yml` | Applique la base HA (PR1) : pfsync sur SYNC (`opt1`) avec ID d'hôte et pair par nœud, plus les trois règles pass SYNC (pfsync, XMLRPC 443, ICMP echo) ; idempotent, sans cible XMLRPC ni CARP pour l'instant |
| `playbooks/ha-xmlrpc.yml` | Configure la synchronisation de configuration XMLRPC sur le primaire uniquement (PR2 : cible `172.16.20.2`, `admin`, alias) et mesure une sonde de propagation d'alias (création, sync, assertion de latence, nettoyage systématique) ; la tâche hasync est idempotente |
| `playbooks/ha-carp.yml` | Applique les VIP CARP (PR3) : LAN `10.10.20.254/24` vhid 1 et WAN `10.10.10.254/24` vhid 2 sur fw1 avec advskew 1, active la synchronisation des règles et des VIP, déclenche la synchro XMLRPC seulement si nécessaire et vérifie que fw2 a reçu les deux VIP avec advskew 101 (BACKUP) tandis que fw1 est MASTER |
| `playbooks/tasks/verify-carp.yml` | Assertions CARP en lecture seule partagées par `ha-carp.yml` et `verify-ha.yml` : rôle (fw1 MASTER, fw2 BACKUP), advskew (1/101), vhid/adresse par interface, pas d'INIT, et `carp.allow`/`demotion`/`preempt` |
| `playbooks/verify-ha.yml` | Lecture seule : vérifie la base hasync/pfsync, le sens de la synchro XMLRPC (cible/identifiants sur fw1, fw2 passive), les options de sync règles/VIP, les règles SYNC chargées, l'interface/pair `pfsync0`, la joignabilité du pair, la configuration des VIP CARP et l'état CARP à l'exécution |
| `playbooks/services-ready.yml` | Applique les services #16 sur CE 2.9.2 : backend Kea DHCP sur les deux nœuds, Kea DHCPv4 HA (`pfsense_dhcp_ha`, primaire fw1 / standby fw2, TCP 8765 + règle `HA Kea DHCP SYNC` sur SYNC), pool LAN 10.10.20.150–199 passerelle/DNS 10.10.20.254, NAT sortant hybride vers la VIP CARP WAN 10.10.10.254, Unbound sur la VIP LAN + lo0 avec `web.lab.local` → 10.10.20.10, drapeaux de synchro et réécriture XMLRPC protégée |
| `playbooks/tasks/verify-services.yml` | Assertions de configuration/exécution en lecture seule partagées par `services-ready.yml` et `verify-services.yml` : backend/Kea rôles HA, pool, règle NAT, résolveur VIP/host override, Kea actif + écouteur 8765, état NAT, réponse drill |
| `playbooks/verify-services.yml` | Vérification autonome en lecture seule des services #16 |
| `playbooks/wan-vip-icmp.yml` | Applique la règle WAN strictement limitée `Connectivity cloud-tester to WAN VIP` (ICMP echo-request `10.10.10.100` → `10.10.10.254`) sur fw1, la synchronise vers fw2 par XMLRPC seulement si nécessaire, puis vérifie via `pfctl -sr` sur les deux nœuds que la règle étiquetée exacte est chargée |
| `playbooks/harness-ssh-key.yml` | Installe la clé publique du harness (`harness_ssh_pubkey`) dans `authorizedkeys` de l'admin sur les deux pare-feux pour un `ssh -o BatchMode=yes` non interactif ; ne remplace que ce champ, idempotent |
| `pfsense-packages.yml` | Base du miroir hors ligne et paquets sudo épinglés (noms de fichiers, versions, sha256) |

## Installation hors ligne de sudo

`pkg.pfsense.org` n'a aucun enregistrement DNS A/AAAA (2026-12-16) ; seul
l'enregistrement SRV `_https._tcp.pkg.pfsense.org` résout, vers
`pkg00-atx.netgate.com` / `pkg01-atx.netgate.com`. Le miroir sert toujours
les paquets : les deux ont été téléchargés depuis
`https://pkg00-atx.netgate.com/pfSense_v2_7_2_amd64-pfSense_v2_7_2/All/`
(fichiers et sha256 exacts dans `pfsense-packages.yml`), vérifiés avec
`sha256sum`, copiés dans `/tmp` sur chaque nœud puis installés sur les deux :

    env ASSUME_ALWAYS_YES=yes pkg add -f /tmp/sudo-1.9.14p3.pkg
    env ASSUME_ALWAYS_YES=yes pkg add -f /tmp/pfSense-pkg-sudo-0.3_8.pkg

## Lancer les vérifications en lecture seule

    cd infra/ansible
    [ -e inventory.ini ] || cp inventory.example.ini inventory.ini   # ignoré par Git
    [ -e vault.yml ] || ansible-vault create vault.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/check-ha.yml

`vault.yml` est un vrai fichier Ansible Vault (mode 600) contenant
`ansible_password` et `ansible_become_password`. La première commande ne le
crée que s'il est absent ; les exécutions suivantes ne l'écrasent jamais.
Le modifier avec `ansible-vault edit vault.yml`, ou passer
`--vault-password-file` vers un fichier hors du dépôt au lieu de
`--ask-vault-pass`.

Les clés hôtes doivent être pré-remplies dans `known_hosts`, car
`ansible.cfg` fixe `host_key_checking = True`. Vérifier les entrées du lab
avant de lancer :

    ssh-keygen -F 10.10.20.252
    ssh-keygen -F 10.10.20.253

Les deux doivent afficher une clé. S'il en manque une, se connecter une fois
manuellement (ou utiliser `ssh-keyscan`) et comparer l'empreinte hors bande ;
ne jamais désactiver la vérification pour contourner une incohérence.

Attendu : `PLAY RECAP` avec `changed=0` et `failed=0` pour fw1 et fw2.

## Appliquer et vérifier la base HA (PR1)

Faire d'abord un snapshot de la paire (`ha-pre`), car `ha-sync.yml` modifie la
configuration en production. Une simulation est en lecture seule :

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/ha-sync.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-sync.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

La PR1 ne configure que pfsync/les ID d'hôte et les règles SYNC ; la
synchronisation de configuration XMLRPC et les IP virtuelles CARP arrivent
dans des PR ultérieures. Une seconde exécution de `ha-sync.yml` doit
rapporter `changed=0`.

## Appliquer et vérifier la synchro XMLRPC (PR2)

`ha-xmlrpc.yml` configure la synchronisation de configuration XMLRPC sur le
primaire uniquement (fw1 cible `172.16.20.2`, utilisateur `admin`, mot de
passe issu de `ansible_password`, alias activés) et laisse fw2 passive. Il
crée ensuite l'alias temporaire `HA_SYNC_PROBE_M3` sur fw1, déclenche
`pfsense_rewrite_config`, interroge fw2 jusqu'à l'apparition de l'alias,
vérifie une latence d'au plus 10 s, puis supprime toujours l'alias (sync fw1
plus filet de sécurité direct sur fw2) :

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-xmlrpc.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-xmlrpc.yml  # hasync : changed=0
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

Mesuré sur la paire en production (2026-12-16) : sonde visible sur fw2 après
**3,753 s** au premier passage et **3,5 s** au second (limite 10 s, 2
tentatives). La tâche hasync rapporte `changed=0` au second passage ; les
tâches de création/suppression/réécriture de la sonde changent à chaque
exécution par conception. `--check` ne prévisualise que le diff hasync : la
sonde est ignorée.

## Appliquer et vérifier les VIP CARP (PR3)

`ha-carp.yml` crée les deux VIP CARP sur le primaire : LAN
`10.10.20.254/24` (vhid 1) et WAN `10.10.10.254/24` (vhid 2), avec
`advbase 1` et `advskew 1`, via
`vault_carp_password | default(ansible_password)`. Il active aussi la
synchronisation des règles de pare-feu et des IP virtuelles, puis déclenche
la synchro XMLRPC seulement si le primaire a changé ou s'il manque une VIP
sur fw2 (une réexécution est `changed=0`). Il interroge la configuration de
fw2 et vérifie que les deux VIP sont arrivées avec **advskew 101**
(`rc.filter_synchronize` ajoute 100 sur le secondaire), puis vérifie l'état
réel sur les deux nœuds :

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-carp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-carp.yml  # changed=0
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

Vérifié sur la paire en production (2026-12-16) : fw1 est MASTER sur les
deux VIP (vhid 1 sur LAN `vtnet1`, vhid 2 sur WAN `vtnet0`, advskew 1) et
fw2 est BACKUP sur les deux avec advskew 101 ; pas d'INIT ni de double
master, `carp.allow=1`, `carp.demotion=0`, `carp.preempt=1` sur les deux. Ne
jamais exécuter le module VIP sur fw2 avec advskew 1 : il stocke 101 après
la synchro, et le passer à 1 rendrait les deux nœuds MASTER. fw2 est
uniquement lue et vérifiée.

## Appliquer et vérifier les services Kea HA/DNS/NAT (#16)

Les deux nœuds doivent être en **pfSense CE 2.9.2** (mis à niveau en place le
2026-12-17 ; `ha-working` reste le point de retour 2.7.2). `pfsensible.core
0.8.0` est supporté sur 2.9.2 ; les étiquettes de règle y utilisent
`tags=user_rule` + `descr=` (`verify-ha.yml`/`wan-vip-icmp.yml` acceptent les
formes 2.7.x et 2.9.2, #124).

`services-ready.yml` bascule les deux nœuds sur le backend Kea DHCP et
redémarre DHCP, configure Kea DHCPv4 HA (fw1 primaire 172.16.20.1, fw2
standby 172.16.20.2, TCP 8765 sur SYNC), le pool LAN 10.10.20.150–199 avec
passerelle/DNS 10.10.20.254, le NAT sortant hybride vers la VIP CARP WAN
10.10.10.254, et Unbound sur 10.10.20.254/lo0 avec `web.lab.local` →
10.10.20.10. Il synchronise vers fw2, attend la fin d'une synchro XMLRPC
déclenchée avant d'écrire le backend Kea local de fw2 (évite qu'elle
l'écrase), puis vérifie les deux nœuds. `verify-services.yml` relance les
contrôles en lecture seule :

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/services-ready.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/services-ready.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-services.yml

Vérifié en réel le 2026-12-17 sur CE 2.9.2 : dernier run `fw1 ok=21
changed=0`, `fw2 ok=9 changed=0` ; `verify-services.yml` PASS sur les deux
changed=0 ; Kea DHCPv4 actif des deux côtés avec session HA TCP 8765 établie
entre 172.16.20.1/.2 ; bail DHCP 10.10.20.150/.151 via la VIP LAN ;
`web.lab.local` résout vers 10.10.20.10 via la VIP LAN et `lab-dns` ; état
HTTPS client NATé vers 10.10.10.254 ; snapshot `services-ready` créé
(sauvegarde de configuration `20261217T084126Z`). La paire a été redémarrée
depuis l'état du snapshot et revérifiée (voir journal de bord).

## Appliquer et vérifier la règle ICMP vers la VIP WAN (#17)

`wan-vip-icmp.yml` garantit une seule règle pass WAN sur fw1, limitée au
testeur cloud : ICMP echo-request de `10.10.10.100` vers la VIP CARP WAN
`10.10.10.254`. Elle n'ouvre pas le WAN en général. fw2 reçoit la règle par la
synchronisation de configuration XMLRPC ; `pfsense_rewrite_config` ne
s'exécute que si la règle a changé ou si elle manque sur fw2, donc une
réexécution rapporte `changed=0`. Le playbook interroge la configuration de
fw2 jusqu'à la règle synchronisée, puis vérifie sur les deux nœuds, via
`pfctl -sr`, que la règle chargée est bien la règle pass attendue
règle pass étiquetée `USER_RULE: Connectivity cloud-tester to WAN VIP` en 2.7.x ou `tags=user_rule`/`descr=Connectivity cloud-tester to WAN VIP` en 2.9.2.

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/wan-vip-icmp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/wan-vip-icmp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/wan-vip-icmp.yml  # changed=0

Vérifié sur la paire réelle (2026-12-17) : la première application a changé
la règle et déclenché la synchro sur fw1 (`fw1 ok=8 changed=2`,
`fw2 ok=2 changed=0`), la règle s'est chargée sur les deux nœuds, et la
réexécution a rapporté `changed=0` sur les deux (`fw1 ok=7`, `fw2 ok=2`).
Réserve opérationnelle : après la première application, fw1 s'est bloquée
(vCPU ~100 %, bannière SSH bloquée) et a été récupérée par `virsh reset fw1` ;
la règle a persisté sur les deux nœuds, CARP a reconvergé (fw1 MASTER /
fw2 BACKUP) et la réexécution idempotente a réussi. Éviter les écritures
GUI/Ansible concurrentes sur des objets synchronisés ; la récupération par
reset est documentée dans `docs/fr/runbooks/snapshot-restore.md`.

## Clé SSH non interactive pour le harness (#18)

`harness-ssh-key.yml` installe la clé publique du harness dans
`authorizedkeys` de l'utilisateur `admin` sur les deux pare-feux, pour que
`ssh -o BatchMode=yes admin@...` fonctionne sans invite de mot de passe. Le
champ encodé en base64 est écrit par une mise à jour `pfsense_phpshell`
protégée suivie de `local_user_set()`, ce qui prend en charge tous les types
de clé OpenSSH (ed25519, RSA, ECDSA, sk-*) ; le corps de la clé est validé par
`ssh-keygen -l` avant toute modification d'un pare-feu. Seul `authorizedkeys`
est géré ; le mot de passe admin et les autres champs de l'utilisateur restent
intacts.

Utiliser la clé existante `~/.ssh/id_ed25519.pub`, ou générer une clé dédiée
(la clé privée reste hors du dépôt et n'est jamais commitée) :

    ssh-keygen -t ed25519 -f ~/.ssh/harness_ed25519 -C "harness@lab"

Choisir une fois le fichier public correspondant ; en cas de clé dédiée,
rendre cette identité par défaut pour les cibles SSH du labo (ou la charger
avec `ssh-add ~/.ssh/harness_ed25519`) afin que vérification, Ansible et
`harness/inject_fault.sh` l'utilisent tous sans `-i` :

    export SSH_PUBKEY="$HOME/.ssh/id_ed25519.pub"   # ou ~/.ssh/harness_ed25519.pub
    # clé dédiée uniquement :
    cat >> ~/.ssh/config <<'EOF'
    Host 10.10.20.252 10.10.20.253
      IdentityFile ~/.ssh/harness_ed25519
      IdentitiesOnly yes
    EOF

Appliquer, puis relancer la même commande pour vérifier l'idempotence
(`changed=0`) :

    HARNESS_SSH_PUBKEY="$(cat "$SSH_PUBKEY")" \
      ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass \
      playbooks/harness-ssh-key.yml

Vérifier depuis l'hôte, sans mot de passe :

    ssh -o BatchMode=yes -o ConnectTimeout=5 admin@10.10.20.252 hostname
    ssh -o BatchMode=yes -o ConnectTimeout=5 admin@10.10.20.253 hostname

`harness/inject_fault.sh planned-fw1` emprunte ce chemin SSH BatchMode ;
`LAB_SSH_USER` / `LAB_FW1` en changent l'utilisateur et la cible. Vérifié en
conditions réelles le 2026-12-17 (pfSense CE 2.9.2, les deux nœuds, clé
Ed25519 par défaut) : application `changed=1` par nœud, réexécution
`changed=0` ; `ssh -o BatchMode=yes ... hostname` a renvoyé `fw1.lab.local` /
`fw2.lab.local` (uid 0) sans invite de mot de passe.
Vérifié aussi en conditions réelles : une clé ECDSA temporaire a été installée
(`changed=1` par nœud), le SSH BatchMode a réussi avec elle, puis la clé
Ed25519 a été restaurée.

Les secrets restent uniquement dans `vault.yml` (ignoré par Git), jamais
dans `inventory.ini` ni `inventory.example.ini`. Ne jamais lancer une
sauvegarde d'interface et une application Ansible en parallèle sur des
objets synchronisés ; faire un
snapshot (`services-ready`) d'abord. Les modules pfsensible ne déclenchent
**pas** seuls la synchronisation XMLRPC : une tâche `pfsense_rewrite_config`
s'en charge.
