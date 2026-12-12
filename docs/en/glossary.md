# Glossary / Glossaire (EN ↔ FR)

Canonical translations used across the repository. Code identifiers and JSON
keys remain English in both languages.

| English | Français | Meaning |
|---|---|---|
| failover | basculement | BACKUP node takes over the VIPs |
| failback | retour au primaire | Primary reclaims MASTER when it returns |
| primary / secondary | primaire / secondaire | Node roles (MASTER/BACKUP are *states*, not roles) |
| Virtual IP (VIP) | adresse IP virtuelle (VIP) | Shared CARP address (`.254` per segment) |
| heartbeat | battement de cœur | CARP multicast advert (~1/s) |
| state table | table d'états | pf connection states replicated by pfsync |
| configuration synchronisation | synchronisation de configuration | XMLRPC primary → secondary copy |
| sync link | lien de synchronisation | Isolated `br-sync` segment |
| planned failover | basculement planifié | Maintenance mode |
| unplanned failover | basculement non planifié | Power loss / crash (`virsh destroy`) |
| split-brain | cerveau coupé en deux | Both nodes MASTER simultaneously |
| steady state | état stable | 30 s of all-green checks before a run |
| run | run / exécution | One experiment execution (`<run-id>`) |
| wrapper / shim | interface relais (shim) | Host macvlan sub-interface for container reachability |
| bridge | pont | Linux L2 bridge (`br-lan`…) |
