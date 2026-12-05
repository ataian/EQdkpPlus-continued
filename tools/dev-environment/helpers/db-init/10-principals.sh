#!/bin/sh
set -eu

password() {
    value=$(sed -n 's/^password=//p' "$1")
    case "$value" in ''|*[!0-9a-f]*) exit 1;; esac
    test "${#value}" -eq 64
    printf '%s' "$value"
}

import_password=$(password /run/secrets/portal_import)
app_password=$(password /run/secrets/portal_app)

# The image invokes this during initialization with networking off.
{
    printf "CREATE USER 'portal_import'@'%%' IDENTIFIED BY '%s';\n" "$import_password"
    printf "CREATE USER 'portal_app'@'%%' IDENTIFIED BY '%s';\n" "$app_password"
    printf '%s\n' \
        "GRANT CREATE, INSERT, SELECT ON portaldev.* TO 'portal_import'@'%';" \
        "GRANT SELECT, INSERT, UPDATE, DELETE ON portaldev.* TO 'portal_app'@'%';"
} | mariadb --defaults-extra-file=/run/secrets/portal_root_client --protocol=socket --batch >/dev/null 2>&1
