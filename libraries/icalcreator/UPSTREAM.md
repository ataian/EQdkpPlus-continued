# iCalcreator

- Source: [iCalcreator v2.40.10](https://github.com/iCalcreator/iCalcreator/tree/789d1a6e9181fd0753e394e17227ee3a3d1e35fd), tag `v2.40.10`, commit `789d1a6e9181fd0753e394e17227ee3a3d1e35fd`.
- Distributed: upstream `autoload.php`, `src/` and `LICENCE`. Portal loads the vendor autoloader directly. Upstream declares LGPL-3.0-or-later and PHP 8.0+ with OpenSSL, SimpleXML and zlib.
- Licence texts are in `LICENCE` and `GPL-3.0.txt`. Source headers identify Kjell-Inge Gustafsson and kigkonsult AB.
- Local PHP 8.3 patch: pass strings to `ctype_digit()` in the sort comparator. The incoming multi-event fixture reproduced the warning before the patch.
- Local incoming Calendar option: parse feed-declared zones before events and preserve wall-clock fields for declared TZIDs PHP cannot represent. UTC acts as a neutral internal carrier for those fields only. Portal displays the wall time without translating it to an instant or using it for exports. The default parse path remains unchanged.
- Local PHP 8.3 patch: rebuild duration intervals from writable fields only. The authorized subscribed-event fixture covers the one-hour reminder.
- Selection on 2026-12-06: the vendor identifies 2.40 as stable PHP 8 and 2.41 as a pre-release line. This is the latest tagged 2.40 patch. There were no published advisories on the vendor repository at review, which is limited to that source. The stable tag dates to 2021-12-03.
