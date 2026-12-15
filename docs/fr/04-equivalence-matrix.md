# 04 — Matrice d'équivalence (topologie de l'énoncé → lab hybride)

L'énoncé prescrit des VM VirtualBox : 1 NGFW, switch virtuel, Windows 10,
Kali, serveur web, serveur AD/DNS, monitoring Elastic, serveur Linux. Le lab
hybride conserve le **cœur pare-feu en pleine fidélité** et remplace les VM
satellites par des conteneurs sur les mêmes segments L2. Les écarts sont
déclarés ici pour qu'un correcteur n'ait jamais à deviner.

| Élément de l'énoncé (original) | Remplacement hybride | Fidélité | Limite connue |
|---|---|---|---|
| NGFW pfSense ×1 (+1 en paire HA) | **2 VM pfSense KVM, inchangées** | Totale | Hyperviseur KVM, pas VirtualBox (écart D1) |
| Switch virtuel | Ponts Linux hôte `br-lan`, `br-cloud`, `br-sync` | Équivalent L2 | Gérés par netplan/NM de l'hôte, pas VirtualBox |
| VM serveur web | Conteneur `web` nginx `.10` | Équivalente pour HTTP | — |
| VM serveur AD/DNS | Conteneur `dns` dnsmasq `.11` (DNS uniquement) | Partielle | **Pas d'Active Directory/Kerberos** (écart D2) |
| VM monitoring Elastic | Conteneur `syslog` `.12` (+ profil Compose Elastic optionnel) | Partielle par défaut | Elastic complet seulement à la demande (RAM) |
| VM cliente Windows 10 | Conteneur `client` Alpine `.100` (+ VM Win10 optionnelle éteinte) | Partielle | Pas de pile Windows sauf si la VM démarre |
| VM d'attaque Kali | Conteneur d'outils `kali` `.101` (profil `attack`) | Équivalente en CLI | Pas d'interface graphique |
| VM serveur Linux | Conteneurs sur l'hôte + VM `linuxsrv` optionnelle `.13` (éteinte par défaut) | Équivalente pour les tests | — |

## Écarts déclarés

- **D1 — KVM au lieu de VirtualBox.** Justification : adaptation aux
  ressources (hôte ≥ 8 Go ; le lab VM complet exige 12–18 Go), ponts/snapshots
  scriptables, CARP documenté fonctionnel sur ponts Linux (macvtap évité).
  Mitigation : étapes de configuration pfSense identiques ; le rapport
  déclare cet écart explicitement. *Validé par l'enseignant : confirmé avec
  l'enseignant le 2026-12-15 que l'architecture hybride est acceptable pour
  le Sujet 8 (écart D1 validé).*
- **D2 — Conteneur DNS au lieu d'AD.** Justification : le Sujet 8 teste la
  **continuité passerelle/DNS via la VIP**, que dnsmasq exerce pleinement.
  Les fonctions AD ne sont pas testées ; si nécessaire, démarrer la VM
  Windows optionnelle. *Validé par l'enseignant : confirmé avec l'enseignant
  le 2026-12-15 que l'architecture hybride est acceptable pour le Sujet 8
  (écart D2 validé).*

Si un enseignant exige littéralement des VM VirtualBox pour une ligne, la VM
correspondante peut être rajoutée (les images sont le seul coût lourd) sans
changer le cœur HA, le plan d'adressage ni les expériences.
