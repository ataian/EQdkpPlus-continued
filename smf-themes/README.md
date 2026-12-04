# SMF-Themes der Stressfreigilde

Die eigenen Themes des Forums `stressfreigilde.de/forum` — Stand 2026-12-04, SMF **2.0.19**.

| Verzeichnis | Rolle |
|---|---|
| `StressfreiV2`, `StressfreiV2.Mobil` | ältere Generation |
| `StressfreiV3`, `StressfreiV3.Mobil` | ältere Generation |
| `StressfreiV4`, `StressfreiV4.Mobil` | Gäste-Theme des produktiven Forums |
| `StressfreiV5` | jüngste Generation |

## Warum das hier liegt und kein SMF-Fork

SMF wird regulär gepflegt: aktuell ist 2.1.8 (2026-10-11), 2.0 ist seit 2026-10-04 End of Life.
Ein Fork des Forums ist deshalb nicht nötig — der Weg ist das normale Upgrade.

Eigener Code ist nur das Theme. Es basiert auf Curve (SMF 2.0); SMF 2.1 verwendet Curve2 mit
geänderten Templates, deshalb läuft ein 2.0-Theme nach dem Upgrade nicht unverändert weiter.
Die Portierung ist die eigentliche Arbeit und der Grund, warum die Themes versioniert sind.

## Nicht hier

- Der SMF-Kern (`Sources/`, `Themes/default/`) ist unveränderter Upstream 2.0.19; im Forum sind
  keine Drittanbieter-Mods eingetragen, nur Core-Patches bis 2022-01-30.
- 13 weitere Themes im Forum (`breen`, `darkday`, `Greeny`, `neon-smf107`, `WoW_2`, …) stammen
  nicht von uns; Herkunft und Lizenz sind ungeklärt. Sie bleiben vorerst auf dem Server.
- `Settings.php` (Datenbankzugang) gehört nie ins Repository.
