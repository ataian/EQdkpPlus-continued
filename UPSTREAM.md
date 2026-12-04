# Upstream-Landschaft

Das Deployment unter `stressfreigilde.de` ist ein vom EQdkp-Release-Builder zusammengeführter
Baum aus **31 Repositories** der GitHub-Organisation [`EQdkpPlus`](https://github.com/EQdkpPlus).
Der Core ist seit 2021 archiviert („Development and Maintenance has ended"), die Plugins stehen
seit 2019/2021 still. Es gibt keinen Upstream mehr, von dem Änderungen nachgezogen werden.

**Baseline dieses Repositories ist deshalb der Produktionsstand vom 2026-12-04**, nicht ein
Upstream-Tag. Die Tabelle dokumentiert, gegen welchen Upstream-Stand gemessen wurde und was
abweicht — als Grundlage für spätere Pflege und für die Frage „woher kommt diese Datei?".

Messung: `diff -rq` je Komponente gegen Tarball des genannten Stands; Rohdaten in
`../recherche/upstream-diff.json`. Build-Artefakte (`index.html`-Platzhalter, entfernte
Docs/Tests, `package.xml`-Metadaten) sind nicht als Abweichung gezählt.

Alle 31 Repositories liegen zusätzlich als **Archiv-Spiegel** außerhalb dieses Repositories:
`../../upstream/eqdkp/<repo>.git` (bare Mirrors, 180 MB, Stand 2026-12-04, Übersicht in
`../../upstream/eqdkp/MANIFEST.md`). Das ist eine Versicherung gegen das Verschwinden der Quellen,
keine Entwicklungsgrundlage.

## Core

| Repo | Gemessen gegen | Abweichung im Repo |
|---|---|---|
| [`core`](https://github.com/EQdkpPlus/core) | Tag `2.3.39` (Commit `80d80433`, 2021-05-04) und `master` (letzter Code-Commit 2021-07-25) | 2 Dateien: `core/article.class.php` (HTTP 403 statt 200 auf der Sperrseite), `infotooltip/infotooltip_feed.php` (fehlendes `include_once core/core.functions.php`) |

## Gamepack

| Repo | Gemessen gegen | Abweichung im Repo |
|---|---|---|
| [`game-wow`](https://github.com/EQdkpPlus/game-wow) | Tag `8.3.23.12` (2021-02-27) | 4 Dateien + 11 Bilder: `wow.class.php` (Version `10.0.0.2`, Rasse 24 Dracthyr, Klasse 13 Evoker), `language/german.php`, `language/english.php`, `objects/bnet_armory.class.php` (Battle.net-API-Anpassung), Icons für Evoker/Dracthyr, `profiles/events/raid-icons.jpg`, ein Hintergrundbild |

## Portalmodule (13)

Alle bis auf `wowprogress` sind unverändert; gemessen gegen den jeweils neuesten Tag des Repos.

| Modul | Repo | Version | Abweichung |
|---|---|---|---|
| articleslider | `portal-articleslider` | 0.2.2 | keine |
| birthday | `portal-birthday` | 2.2.1 | keine |
| lastraids | `portal-lastraids` | 3.0.2 | keine |
| latestposts | `portal-latestposts` | 3.3.1 | keine |
| menu | `portal-menu` | 0.1.0 | keine |
| mybars | `portal-mybars` | 2.0.3 | keine |
| nextevents | `portal-nextevents` | 2.1.6 | keine |
| quickpolls | `portal-quickpolls` | 0.3.1 | keine |
| realmstatus | `portal-realmstatus` | 2.0.15 | keine (deckungsgleich mit Upstream-`master`) |
| recruitment | `portal-recruitment` | 2.0.8 | keine |
| voice | `portal-voice` | 0.2.15 | keine eigene Änderung — älterer Stand als `master` (0.3.0) |
| whoisonline | `portal-whoisonline` | 0.3.3 | keine |
| wowprogress | `portal-wowprogress` | 0.5.1 | eigene Änderung: Datenquelle von wowprogress.com (Cloudflare) auf Raider.IO-API umgestellt, Kopfzeile verlinkt das Gildenprofil |

## Plugins (7)

Alle unverändert, gemessen gegen ihren jeweils letzten Tag.

| Plugin | Repo | Version |
|---|---|---|
| boardpns | `plugin-boardpns` | 0.2.2 |
| epgpimport | `plugin-epgpimport` | 0.3.1 |
| guildrequest | `plugin-guildrequest` | 1.1.15 |
| localitembase | `plugin-localitembase` | 1.2.4 (Dateien; DB-Eintrag 1.1.0, Status 0 = halb installiert) |
| mediacenter | `plugin-mediacenter` | 2.2.11 |
| raidlogimport | `plugin-raidlogimport` | 0.7.3.14 |
| shoutbox | `plugin-shoutbox` | 1.0.4 |

## Templates (9)

Abweichungen sind Build-Metadaten (`package.xml`) sowie `custom.css`/`index.tpl`/CSS in einigen
Styles; dort ist teils offen, ob es Release-Stand oder lokale Anpassung ist. Das Evoker-Icon
`images/wow_classes/13.png` stammt aus dem Dragonflight-Patch.

| Style | Repo | Abweichung |
|---|---|---|
| eqdkp_bfa | `template-eqdkp_bfa` | `package.xml`, Icon `13.png` |
| eqdkp_bluesky | `template-eqdkp_bluesky` | `package.xml` |
| eqdkp_clean | `template-eqdkp_clean` | `custom.css`, `email.tpl`, `eqdkp_clean.css`, `eqdkp_clean.js`, `index.tpl` |
| eqdkp_diablo | `template-eqdkp_diablo` | `custom.css`, `package.xml` |
| eqdkp_legion | `template-eqdkp_legion` | `custom.css`, `package.xml` |
| eqdkp_luna | `template-eqdkp_luna` | `package.xml` |
| eqdkp_modern | `template-eqdkp_modern` | `eqdkp_modern.css`, `index.tpl` |
| eqdkp_neon | `template-eqdkp_neon` | `package.xml` |
| eqdkp_wod | `template-eqdkp_wod` | `custom.css`, `package.xml` |

## SMF (nicht Teil dieses Repositories)

- Forum: **SMF 2.0.19**, Theme-Anpassungen siehe `../forum/`.
- `SimpleMachines/SMF` führt nur noch `release-2.1` und `release-3.0`; einen 2.0-Zweig gibt es
  nicht mehr. 2.0 ist seit 2026-10-04 End of Life, aktuell ist 2.1.8 (2026-10-11).
- Deshalb **kein Fork**: der Weg ist das reguläre Upgrade. Eigen ist nur das Theme
  (`StressfreiV2`–`V5` plus Mobilvarianten) — 2.0-Themes laufen nicht unverändert auf 2.1,
  die Portierung ist eigene Arbeit.
- Keine Drittanbieter-Mods eingetragen; im `Sources/`-Baum stehen ausschließlich die
  Standarddateien von SMF 2.0, die 12 Core-Patches enden 2022-01-30.
