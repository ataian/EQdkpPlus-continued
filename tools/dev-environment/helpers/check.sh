#!/bin/sh
set -eu

lint() {
    command -v php >/dev/null || return 127
    find "$1" \( -path "$1/.git" -o -path "$1/archived" -o -path "$1/smf-themes" -o \
        -path "$1/libraries/twitter/twitter.config.php" \) -prune -o \
        -type f -name '*.php' -exec /bin/sh -c '
            status=0
            for file do
                if ! php -l "$file" >/dev/null 2>&1; then
                    printf "PHP lint failed: %s\n" "$file" >&2
                    status=1
                fi
            done
            exit "$status"
        ' lint {} +
}

php -r '
    if (PHP_MAJOR_VERSION !== 8 || PHP_MINOR_VERSION !== 3) exit(1);
    foreach (["mysqli","zlib","zip","SimpleXML","gd","mbstring","openssl","hash"] as $extension) {
        if (!extension_loaded($extension)) exit(2);
    }
    $key = random_bytes(32);
    $iv = random_bytes(16);
    $cipher = openssl_encrypt("phase1", "aes-256-ctr", $key, OPENSSL_RAW_DATA, $iv);
    if ($cipher === false || openssl_decrypt($cipher, "aes-256-ctr", $key, OPENSSL_RAW_DATA, $iv) !== "phase1") exit(3);
    if (hash("sha256", "abc") !== "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") exit(4);
'

if [ "${1:-}" = controls ]; then
    fixture=$(mktemp -d)
    trap 'rm -rf -- "$fixture"' EXIT
    printf '<?php echo 1;\n' > "$fixture/good.php"
    lint "$fixture"
    printf '<?php echo ( ;\n' > "$fixture/bad.php"
    if lint "$fixture"; then exit 1; fi
    if (PATH="$fixture"; lint "$fixture"); then exit 1; else test "$?" -eq 127; fi
    printf '%s\n' 'PHP 8.3 runtime, valid lint, invalid lint and missing-PHP controls passed'
    exit 0
fi

lint .
