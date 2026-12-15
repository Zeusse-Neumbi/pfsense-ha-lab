# Procédure — Basculement manuel / retour au primaire

## Basculement planifié (mode maintenance)

1. Sur l'interface de FW1 : `Status > CARP (failover)` → **Enter Persistent
   CARP Maintenance Mode**. FW2 (skew ≈101) devient MASTER en ~1–3 s.
2. Vérifier : `Status > CARP` sur FW2 affiche MASTER pour LAN@1 et WAN@2 ;
   les clients continuent via `10.10.20.254`.
3. Travailler sur FW1. Ensuite : **Leave Persistent CARP Maintenance Mode** —
   FW1 reprend MASTER par préemption (comportement par défaut).

Ne jamais mettre les deux nœuds en mode maintenance simultanément (les deux
annoncent un skew de 254 — comportement imprévisible). *Temporarily Disable
CARP* est l'autre bouton de la même page ; il n'est pas conservé après
redémarrage, contrairement au mode maintenance.

## Basculement non planifié

```bash
virsh -c qemu:///system destroy fw1     # perte de courant simulée (expériences E03/E04)
virsh -c qemu:///system start fw1       # retour : FW1 reprend MASTER par préemption
```

Surveiller les pings continus depuis le conteneur client pendant toute
l'opération. Si FW1 revient en BACKUP au lieu de MASTER, vérifier
`sysctl net.inet.carp.demotion` sur FW1 (non-zéro = auto-rétrogradation due
à une interface en panne ; corriger la cause d'abord, puis utiliser
*Reset CARP Demotion Status* seulement s'il est bloqué).
