# archived/ — stillgelegte Bestandteile

Hier liegen Teile des ursprünglichen Portalbaums, die die laufende Instanz **nicht** ausliefert.
Sie sind nicht gelöscht, sondern nur aus dem aktiven Baum genommen: gleiche relative Struktur wie
vorher, damit sie sich mit einem Befehl zurückholen lassen.

Stand der Aussonderung: 2026-12-04, belegt in `recherche/themes-iststand.md` (Projektordner,
außerhalb dieses Repos).

## Was hier liegt und warum

| Pfad | Inhalt | Grund |
|---|---|---|
| `templates/eqdkp_bluesky`, `…_clean`, `…_diablo`, `…_legion`, `…_luna`, `…_modern`, `…_neon`, `…_wod` | acht EQdkp-Styles | installiert, aber von keinem Benutzer genutzt; aktiv ist `templates/eqdkp_bfa` (Style 16, `default_style_overwrite` = 1) |
| `plugins/localitembase` | Plugin | in der Datenbank auf Status 0 (deaktiviert) |
| `portal/recruitment`, `portal/voice`, `portal/quickpolls`, `portal/realmstatus` | vier Portalmodule | in keinem der drei Layouts platziert (Layout 1 „Standard", 2 „stressfrei", 3 „Mobile") |
| `smf-themes/StressfreiV2`, `…V2.Mobil`, `…V3`, `…V3.Mobil`, `…V4.Mobil`, `…V5` | sechs SMF-Themes | im Forum registriert, aber von keinem Mitglied gewählt; aktiv ist `StressfreiV4` (Gäste und 20 Mitglieder) |

Umfang: 3.069 Dateien, 23 MB (33 MB belegt).

## Zurückholen

```bash
git mv archived/templates/eqdkp_wod templates/
git mv archived/smf-themes/StressfreiV5 smf-themes/
```

Mehr ist nicht nötig — die Verzeichnisse behalten ihren Namen und ihre innere Struktur.

## Was das für Lizenzen bedeutet

Solange diese Teile hier liegen und nicht ausgeliefert oder weitergegeben werden, brauchen sie
keine Lizenzklärung. Wer eines davon zurückholt und veröffentlicht, muss Herkunft und Lizenz
vorher klären — bei den SMF-Themes steht die Angabe in `theme_info.xml` und den Lizenzdateien,
bei den EQdkp-Styles in der Style-Verwaltung (`style_author`, `style_contact`).

Hinweis: `StressfreiV2` und `StressfreiV2.Mobil` tragen in ihrer `theme_info.xml` den Namen
**BlackRain V.2**, sind also von einem Fremd-Theme abgeleitet. Das betrifft nur diese beiden.

## Nicht hier, sondern weiterhin im Baum

`templates/base_template` und `templates/maintenance` sind Framework-Bestandteile und bleiben
ebenso wie die sechs aktiven Plugins und `smf-themes/StressfreiV4`.
