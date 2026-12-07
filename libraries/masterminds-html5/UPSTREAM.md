# Masterminds HTML5-PHP

- Package `masterminds/html5`, stable release `2.12.0`, upstream commit `15e16663bd6f512352209d0e3a789c0a691c0d9b`. [Release](https://github.com/Masterminds/html5-php/releases/tag/2.12.0) · [Packagist](https://packagist.org/packages/masterminds/html5)
- The supplied dist archive has SHA-256 `b902de978c46b17ddef7303ab38fa4f4fadbcb7735cbb3b4c033650dbf2bdbc5`. Brann matched it against the Packagist pin, verified upstream commit and archive blobs on 2026-12-07.
- The 19 PHP files in `src/`, `LICENSE.txt` and `CREDITS` are unchanged upstream bytes. The local autoloader follows upstream's PSR-4 mapping. Upstream declares MIT, PHP 7.4 or newer, `ext-dom` and `ext-mbstring`. The shipped licence includes the html5lib attribution.
- Portal uses this parser only to select the first image for article and category previews. The parsed tree does not replace stored content or rendered article markup.
- Brann's upstream advisory check on 2026-12-07 found `GHSA-6c7p-58mg-f5jv` and `GHSA-pj59-fvjc-74pp`, both listing versions through 2.11.0 as affected and 2.12.0 as patched. The check is bounded to that date and listing. [Upstream advisories](https://github.com/Masterminds/html5-php/security)
