# Glossaire / Glossary (FR ↔ EN)

Traductions canoniques utilisées dans tout le dépôt. Les identifiants de code
et les clés JSON restent en anglais dans les deux langues.

| Français | English | Signification |
|---|---|---|
| basculement | failover | Le nœud BACKUP prend les VIP |
| retour au primaire | failback | Le primaire reprend MASTER à son retour |
| primaire / secondaire | primary / secondary | Rôles des nœuds (MASTER/BACKUP sont des *états*, pas des rôles) |
| adresse IP virtuelle (VIP) | Virtual IP (VIP) | Adresse CARP partagée (`.254` par segment) |
| battement de cœur | heartbeat | Annonce multicast CARP (~1/s) |
| table d'états | state table | États de connexion pf répliqués par pfsync |
| synchronisation de configuration | configuration synchronisation | Copie XMLRPC primaire → secondaire |
| lien de synchronisation | sync link | Segment isolé `br-sync` |
| basculement planifié | planned failover | Mode maintenance |
| basculement non planifié | unplanned failover | Perte de courant / crash (`virsh destroy`) |
| cerveau coupé en deux | split-brain | Les deux nœuds MASTER simultanément |
| état stable | steady state | 30 s de contrôles verts avant un run |
| run / exécution | run | Une exécution d'expérience (`<run-id>`) |
| interface relais (shim) | shim | Sous-interface macvlan hôte pour joindre les conteneurs |
| pont | bridge | Pont Linux L2 (`br-lan`…) |
