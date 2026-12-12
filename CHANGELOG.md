# Changelog

## [3.0.0]

### Changed

- Require PHP 8.3.0 or later.

### Fixed

- Give calendar feeds and single downloads stable event IDs and attach feed reminders to their raid events.
- Validate the tooltip Referer fallback and escape the installer path check as UTF-8 before bootstrap.

## [2.3.40] - 2026-12-06

### Fixed

- Preserve Portal's legacy input and display text representations on PHP 8.3.
- Replace the two legacy iCalcreator distributions and migrate Portal calendar feeds and downloads.
- Apply event visibility checks to single-event and attendance exports and use the exchange key owner for feed selection.
- Declare template cache fields and preserve literal article text in RSS XML.
- Use the existing UTF-8 route for native calendar event links.
- Advance the stored core version with its repository reset under the existing database rights.
- Keep raid tooltips usable without outbound transports and allow calendar exports without a configured server name.

## [2.3.40] — PHP 7.4 reference

### Fixed

- Share completed Portal sign-ins with SMF 2 and preserve independent native Forum sessions.
- Report incomplete Forum logout on the Portal login and account deletion paths.
- Preserve the Raid-Log-Import item lookup correction from `main`.
- Keep unused themes, styles, modules and the disabled plugin in `archived/`.
