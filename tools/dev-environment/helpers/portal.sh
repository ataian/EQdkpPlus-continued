#!/bin/sh
set -eu
test "$(cat /opt/stressfrei-synthetic)" = "@CANDIDATE@"
test ! -e /var/www/html/.phase1-ready && test ! -L /var/www/html/.phase1-ready || exit 1
test -f /var/www/html/config.php
test -d /var/www/html/data
# Only private application state is writable.
data=/var/www/html/data/@DATA_FOLDER@
chown www-data:www-data /var/www/html/data "$data" "$data/tmp"
exec apache2-foreground
