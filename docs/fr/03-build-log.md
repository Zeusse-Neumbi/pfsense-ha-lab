# 03 — Journal de bord (lab notebook)

Journal chronologique append-only. Les erreurs et impasses sont consignées,
pas supprimées — elles font partie de la méthode (voir protocole §5).

| Date (UTC) | Phase | Action / observation | Résultat |
|---|---|---|---|
| 2026-12-12 | 0 squelette | Dépôt créé (documentation, modèles, souches du harnais). Aucun téléchargement, aucune installation, aucune VM ni conteneur créé. Faits hôte préliminaires mesurés en lecture seule (voir `00-host-inventory.md`) : 15 Gio de RAM, 13 Go libres (critique), `/dev/kvm` présent, `virsh`/`ansible` absents. | Squelette créé ; `make check` vert (à vérifier au premier lancement) |

<!-- Ajouter les nouvelles lignes au-dessus de ce commentaire. Horodatages en UTC. -->
