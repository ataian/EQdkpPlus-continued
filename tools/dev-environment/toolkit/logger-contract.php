<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('EQDKP_INC', true);
abstract class gen_class {}
require '/workspace/core/plus_debug_logger.class.php';

$logger = new plus_debug_logger(false, false);
$directory = new ReflectionProperty(plus_debug_logger::class, 'logfile_folder');
$directory->setValue($logger, getcwd() . '/');
$marker = 'Phase 1 logger control';
try {
    $logger->add_logfile_entry('unknown', $marker);
} catch (Error $error) {
    if ($error->getMessage() === 'Call to undefined function error_log()'
        && $error->getFile() === '/workspace/core/plus_debug_logger.class.php') {
        printf("Call to undefined function error_log() at core/plus_debug_logger.class.php:%d\n", $error->getLine());
    }
    exit(1);
}

if (ini_get('display_errors') || !ini_get('log_errors')
    || !is_file('unknown.log') || !str_ends_with(file_get_contents('unknown.log'), "\t$marker\n")) {
    exit(1);
}
echo "Portal logger appended the synthetic marker in the private test directory\n";
