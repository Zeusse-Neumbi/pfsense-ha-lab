# infra/ansible — Réconciliation pfSense (Phase 8)

[English](README.en.md)

Objectif : garder la configuration HA construite via l'interface
reproductible en code avec la collection communautaire
**`pfsensible.core`**. L'interface reste canonique pour l'apprentissage et
les captures ; le playbook est en lecture seule et doit rapporter
**zéro changement** par rapport à elle.

Vérifié le 2026-12-16 contre la paire en production : ansible-core 2.22.1,
pfsensible.core 0.8.0, sudo 1.9.14p3, pfSense-pkg-sudo 0.3_8.

| Fichier | Rôle |
|---|---|
| `requirements.yml` | Déclare `pfsensible.core`, épinglé à `0.8.0` vérifié (`ansible-galaxy collection install -r requirements.yml`) |
| `ansible.cfg` | `inventory.ini` par défaut, chemins de collections local + utilisateur, vérification stricte des clés hôtes (`known_hosts` doit être pré-rempli) |
| `inventory.example.ini` | Exemple, **non secret** : copier vers `inventory.ini` (ignoré par Git) ; fw1/fw2 (`10.10.20.252/.253`), SSH en `admin`, interpréteur, IP et sous-réseaux WAN/LAN/SYNC attendus |
| `playbooks/check-ha.yml` | Lecture seule : assertions de configuration de base + prérequis sudo ; chaque tâche rapporte `changed=0` |
| `playbooks/ha-sync.yml` | Applique la base HA (PR1) : pfsync sur SYNC (`opt1`) avec ID d'hôte et pair par nœud, plus les trois règles pass SYNC (pfsync, XMLRPC 443, ICMP echo) ; idempotent, sans cible XMLRPC ni CARP pour l'instant |
| `playbooks/ha-xmlrpc.yml` | Configure la synchronisation de configuration XMLRPC sur le primaire uniquement (PR2 : cible `172.16.20.2`, `admin`, alias) et mesure une sonde de propagation d'alias (création, sync, assertion de latence, nettoyage systématique) ; la tâche hasync est idempotente |
| `playbooks/verify-ha.yml` | Lecture seule : vérifie la base hasync/pfsync, le sens de la synchro XMLRPC (cible/identifiants sur fw1, fw2 passive), les règles SYNC chargées, l'interface/pair `pfsync0` et la joignabilité du pair |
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

Les secrets restent uniquement dans `vault.yml` (ignoré par Git), jamais
dans `inventory.ini` ni `inventory.example.ini`. Ne jamais lancer une
sauvegarde d'interface et une application Ansible en parallèle sur des
objets synchronisés ; faire un
snapshot (`ha-working`) d'abord. Les modules pfsensible ne déclenchent
**pas** seuls la synchronisation XMLRPC : le handler `pfsense_rewrite_config`
s'en charge.
