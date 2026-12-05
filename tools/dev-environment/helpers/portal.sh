#!/bin/sh
set -eu
test "$(cat /opt/stressfrei-synthetic)" = "@CANDIDATE@"
test -f /var/www/html/config.php
test -d /var/www/html/data
# Only private application state is writable.
chown www-data:www-data /var/www/html/data /var/www/html/data/@DATA_FOLDER@ /var/www/html/data/@DATA_FOLDER@/tmp
exec apache2-foreground
