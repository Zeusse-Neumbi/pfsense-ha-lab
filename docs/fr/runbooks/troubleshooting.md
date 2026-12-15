# Procédure — Dépannage HA

| Symptôme | Cause probable | Vérification / correction |
|---|---|---|
| Les deux nœuds MASTER | Battlements CARP non échangés (L2) | Type bridge (pas macvtap) ; VHID/mot de passe/masque concordants par VIP ; `tcpdump -i br-lan proto 112` ; tap UP et FDB (`bridge fdb show br-lan`) |
| VIP bloquée en INIT | Interface sans lien | `virsh -c qemu:///system domiflist fw1` ; câble connecté ; bon pont par NIC |
| Primaire bloqué en BACKUP | Rétrogradation bloquée non-zéro | `sysctl net.inet.carp.demotion` sur FW1 ; corriger l'interface en panne d'abord |
| Échec de synchronisation XMLRPC | Mot de passe/port/protocole discordants ; règle SYNC manquante ; ordre d'interfaces différent | Journaux système FW1 ; HTTPS 443 des deux côtés ; comparer les sections interfaces des `config.xml` |
| pfsync ne synchronise pas | Règle/interface/peer incorrect | Autoriser le protocole pfsync sur SYNC ; IP peer croisées ; ping SYNC ; les deux Host IDs dans le statut |
| Kea HA hors ligne | 8765/8766 bloqués ; horloges désynchronisées ; DUID cloné | Règles SYNC ; NTP des deux côtés ; installations fraîches (pas de clone brut) |
| Passerelle WAN down | Passerelle cloud-shim/NAT ne répond pas en ICMP | Définir l'IP de monitoring `8.8.8.8` ou désactiver le monitoring de cette passerelle |
| Pas d'Internet après les VIP | NAT sortant encore sur l'IP d'interface, ou blocage privé/bogon WAN actif | NAT hybride → VIP WAN ; décocher les deux blocages sur WAN |
| Le basculement casse les sessions | pfsync désactivé ou NAT hors VIP | Logique d'ablation E04 ; vérifier l'adresse de traduction dans les règles NAT |

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).
