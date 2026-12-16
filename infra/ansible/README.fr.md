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
| `ansible.cfg` | `inventory.ini` par défaut, chemins de collections local + utilisateur, vérification des clés hôtes adaptée au lab |
| `inventory.ini` | Suivi, **non secret** : fw1/fw2 (`10.10.20.252/.253`), SSH en `admin`, interpréteur, IP et sous-réseaux WAN/LAN/SYNC attendus |
| `playbooks/check-ha.yml` | Lecture seule : assertions de configuration de base + prérequis sudo ; chaque tâche rapporte `changed=0` |
| `pfsense-packages.yml` | Base du miroir hors ligne et paquets sudo épinglés (noms de fichiers, versions, sha256) |

## Installation hors ligne de sudo

`pkg.pfsense.org` n'a aucun enregistrement DNS A/AAAA (2026-12-16) ; seul
l'enregistrement SRV `_https._tcp.pkg.pfsense.org` résout, vers
`pkg00-atx.netgate.com` / `pkg01-atx.netgate.com`. Le miroir sert toujours
les paquets : les deux ont été téléchargés depuis
`https://pkg00-atx.netgate.com/pfSense_v2_7_2_amd64-pfSense_v2_7_2/All/`
(fichiers et sha256 exacts dans `pfsense-packages.yml`), vérifiés avec
`sha256sum`, copiés dans `/tmp` sur chaque nœud puis installés sur les deux :

    env ASSUME_ALWAYS_YES=yes pkg add -f sudo-1.9.14p3.pkg
    env ASSUME_ALWAYS_YES=yes pkg add -f pfSense-pkg-sudo-0.3_8.pkg

## Lancer les vérifications en lecture seule

    cd infra/ansible
    install -m 600 /dev/null vault.yml   # ignoré par Git
    vi vault.yml                        # ansible_password, ansible_become_password
    ansible-playbook -i inventory.ini -e @vault.yml playbooks/check-ha.yml

Attendu : `PLAY RECAP` avec `changed=0` et `failed=0` pour fw1 et fw2.

Les secrets restent uniquement dans `vault.yml` (ignoré par Git), jamais
dans `inventory.ini`. Ne jamais lancer une sauvegarde d'interface et une
application Ansible en parallèle sur des objets synchronisés ; faire un
snapshot (`ha-working`) d'abord. Les modules pfsensible ne déclenchent
**pas** seuls la synchronisation XMLRPC : le handler `pfsense_rewrite_config`
s'en charge.
