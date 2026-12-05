#!/bin/sh
set -eu
test "$(cat /opt/stressfrei-synthetic)" = "@CANDIDATE@"
if [ -e /var/www/html/.phase1-ready ] || [ -L /var/www/html/.phase1-ready ]; then
    test "$(cat /var/www/html/.phase1-ready)" = "@CANDIDATE@"
fi
test -f /var/www/html/config.php
test -d /var/www/html/data
# Only private application state is writable.
data=/var/www/html/data/@DATA_FOLDER@
chown www-data:www-data /var/www/html/data "$data" "$data/tmp" "$data/repository" "$data/repository/tmp"
exec apache2-foreground
