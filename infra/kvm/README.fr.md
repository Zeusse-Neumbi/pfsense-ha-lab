# infra/kvm — Couche KVM/libvirt

[English](README.en.md)

| Fichier | Rôle |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Modèles de domaine libvirt : 1 vCPU, 2 Go de RAM, disque virtio + 3 NIC virtio en `type='bridge'` sur `br-cloud`/`br-lan`/`br-sync`, `<cpu mode='host-passthrough'>` |
| `host-bridges.sh` | **Vérification seule par défaut** : affiche les ponts/shim qu'il créerait. `--apply` exige `LAB_CONFIRM=YES` et root |
| `cloud-nat.nft` | Masquerade nftables pour le segment cloud (NAT hôte via `cloud-shim`) |

## Choix de modèle non négociables (voir le protocole de recherche)

- Type d'interface **bridge**, jamais macvtap/direct — CARP sur macvtap est
  rapporté cassé ; les ponts Linux transmettent correctement les battements
  multicast.
- Aucun `macTableManager="libvirt"` nulle part — il peut casser le multicast
  et les changements de MAC initiés par l'invité (MAC virtuelles CARP).
- Ordre des NIC identique sur les deux domaines : WAN, LAN, SYNC. La
  synchronisation XMLRPC le suppose.
- Les chemins disque/ISO pointent vers `/var/lib/libvirt/images/` —
  **ce squelette ne télécharge rien** ; la Phase 2 fournira l'ISO officiel
  pfSense CE.

Application (Phases 1–2 uniquement, après relecture) : `virsh define domain-fw1.xml`.
