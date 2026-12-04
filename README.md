# EQdkpPlus-continued

Fortführung des Gildenportals **stressfreigilde.de** (EQdkp Plus 2.3.39.0).

Der Upstream `EQdkpPlus/core` ist archiviert, die Entwicklung wurde 2021 eingestellt. Dieses
Repository enthält deshalb den **kompletten, lauffähigen Portalbaum** statt eines Forks: der
erste Commit ist der Stand, der am 2026-12-04 auf dem Produktivserver lag.

- Quelle: `stressfreigilde.de`, `/var/www/vhosts/stressfreigilde.de/httpdocs/eqdkp2`
- Dort gibt es **keine Versionskontrolle** (kein `.git`, `.svn`, `.hg`); der Stand wurde per `tar`
  über SSH gezogen.
- Abweichungen gegen die 31 Upstream-Repositories: [UPSTREAM.md](UPSTREAM.md)
- Nicht im Repository: `data/` (3,0 GB Cache), `news/` (182 MB Artikelbilder), `config.php`
  (Zugangsdaten, Vorlage: `config.php.example`), `install_*_backup/` — diese Pfade bleiben auf dem
  Server. Ein Repository ersetzt kein Backup.

**Betriebsstand:** PHP 7.4.33 (EOL), Apache 2.4.58, MariaDB 10.11, DB `stressfreisql6`, Prefix
`eqdkp10_`. Ziel ist PHP 8.3; die bekannten harten Brüche stehen in `libraries/icalcreator`,
`libraries/diff/engine.php` und `libraries/phpseclib`.

Der folgende Text ist der unveränderte Upstream-README.

---

# EQdkp Plus Core (Upstream)
[![Build Status](https://travis-ci.org/EQdkpPlus/core.svg?branch=master)](https://travis-ci.org/EQdkpPlus/core)

## Installation
See this [wiki article](https://eqdkpplus.github.io/wiki/wiki/Installation.html)

## Extensions
See this [GitHub Page](https://eqdkpplus.github.io/).

## Support

As the Development and Maintenance of EQdkp Plus has ended, we don't provide support anymore.

## Buy us a Beer

If you find EQdkp Plus still useful, you can buy us a beer using [PayPal](https://paypal.me/EQdkpPlus).

## License
Copyright (C) 2006-2021 EQdkp-Plus Developer Team

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as published
by the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.

