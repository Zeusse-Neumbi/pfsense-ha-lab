# infra/ansible — Réconciliation pfSense (Phase 8)

[English](README.en.md)

Objectif : prouver que la configuration HA construite via l'interface
(Phases 5–8) est reproductible en code, avec la collection communautaire
**`pfsensible.core`**. L'interface reste canonique pour l'apprentissage et
les captures ; Ansible tourne en mode check et doit rapporter **zéro diff**
par rapport à l'état construit en interface.

| Fichier | Rôle |
|---|---|
| `requirements.yml` | Déclare `pfsensible.core`, épinglé à la version testée `0.8.0` (dernière version disponible/testée sur Galaxy) — **non installé par le squelette** (`ansible-galaxy collection install -r requirements.yml` en Phase 8) |
| `ansible.cfg` | Chemin local des collections, vérification des clés hôtes pour les IP du lab |
| `inventory.example.ini` | fw1/fw2 joignables via `lan-shim` (`10.10.20.252/.253`), SSH en `admin` |
| `playbooks/check-ha.yml` | Squelette : d'abord des assertions en lecture seule (entrées du statut CARP, paramètres de synchronisation), tâches d'écriture ajoutées en Phase 8 |

Mises en garde connues (README de la collection) : les modules exigent root
sur pfSense et nécessitent le paquet sudo sur pfSense (`pfSense-pkg-sudo`) ;
ce prérequis fait l'objet d'un suivi (issue) et n'est **pas résolu ici**, donc
Ansible n'est **pas encore vérifié contre les pare-feux** — ne pas le
considérer comme fonctionnel contre eux pour l'instant. Ils ne déclenchent
**pas** seuls la
synchronisation XMLRPC — le handler `pfsense_rewrite_config` s'en charge.
Ne jamais lancer des sauvegardes d'interface et des applications Ansible
en parallèle sur des objets synchronisés ; snapshot d'abord (`ha-working`).
Les secrets vont dans un fichier Ansible Vault (`vault.yml`, ignoré par
Git), jamais dans l'exemple d'inventaire.
