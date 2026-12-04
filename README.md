# EQdkpPlus-continued

Fortführung des Gildenportals **stressfreigilde.de** (EQdkp Plus 2.3.39.0).

Der Upstream `EQdkpPlus/core` ist archiviert, die Entwicklung wurde 2021 eingestellt. Dieses
Repository enthält deshalb den **kompletten, lauffähigen Portalbaum** statt eines Forks: der
erste Commit ist der Stand, der am 2026-12-04 auf dem Produktivserver lag.

- Quelle: `stressfreigilde.de`, `/var/www/vhosts/stressfreigilde.de/httpdocs/eqdkp2`
- Dort gibt es **keine Versionskontrolle** (kein `.git`, `.svn`, `.hg`); der Stand wurde per `tar`
  über SSH gezogen.
- Abweichungen gegen die 31 Upstream-Repositories: [UPSTREAM.md](UPSTREAM.md)
- Original-README des Upstream: [README.upstream.md](README.upstream.md)
- Nicht im Repository: `data/` (3,0 GB Cache), `news/` (182 MB Artikelbilder), `config.php`
  (Zugangsdaten, Vorlage: `config.php.example`), `install_*_backup/` — diese Pfade bleiben auf dem
  Server. Ein Repository ersetzt kein Backup.

**Betriebsstand:** PHP 7.4.33 (EOL), Apache 2.4.58, MariaDB 10.11, DB `stressfreisql6`, Prefix
`eqdkp10_`. Ziel ist PHP 8.3; die bekannten harten Brüche stehen in `libraries/icalcreator`,
`libraries/diff/engine.php` und `libraries/phpseclib`.

## Was der Baum enthält

Nur das, was die Instanz tatsächlich ausliefert:

- `templates/eqdkp_bfa` (aktiver Style 16) sowie `templates/base_template` und
  `templates/maintenance` als Framework-Bestandteile
- sechs aktive Plugins: `boardpns`, `epgpimport`, `guildrequest`, `mediacenter`,
  `raidlogimport`, `shoutbox`
- neun Portalmodule, die in den Layouts platziert sind: `articleslider`, `birthday`, `lastraids`,
  `latestposts`, `menu`, `mybars`, `nextevents`, `whoisonline`, `wowprogress`
- `smf-themes/StressfreiV4` (Gäste- und Mitglieder-Theme des Forums)

## `archived/` — stillgelegt, nicht gelöscht

Acht ungenutzte EQdkp-Styles, sechs ungenutzte SMF-Themes, das deaktivierte Plugin
`localitembase` und vier nicht platzierte Portalmodule liegen unter [archived/](archived/README.md)
in ihrer alten relativen Struktur. Zurückholen mit einem `git mv`, Einzelheiten in der dortigen
README.

## Lizenz

AGPL-3.0, Copyright (C) 2006–2021 EQdkp-Plus Developer Team. Der vollständige Lizenztext steht im
[Original-README des Upstream](README.upstream.md#license) und in den Lizenz-Headern der Dateien.
