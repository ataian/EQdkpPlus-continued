<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

// Isolate the same game lookup that the article template makes while building CSS.
define('EQDKP_INC', true);

abstract class gen_class {
    public function __get($name) {
        return registry::register($name);
    }
}

class registry {
    public static array $services = [];

    public static function register($name) {
        return self::$services[$name] ?? throw new LogicException('Unexpected fixture dependency');
    }
}

final class ProfileWrite extends RuntimeException {}

require '/workspace/core/game.class.php';
require '/workspace/games/dummy/dummy.class.php';

$dummy = (new ReflectionClass(dummy::class))->newInstanceWithoutConstructor();
$dummy->lang = 'english';
(new ReflectionProperty(dummy::class, 'path'))->setValue($dummy, '/workspace/games/dummy/');
registry::$services['dummy'] = $dummy;
registry::$services['pdh'] = new class {
    public function put($module, $action, $arguments) {
        if ([$module, $action, $arguments] !== ['profile_fields', 'delete_fields_by_name', [['class']]]) {
            throw new LogicException('Unexpected fixture write');
        }
        throw new ProfileWrite();
    }
};

function templateClasses(string $hash): array {
    registry::$services['config'] = new class($hash) {
        public function __construct(private string $hash) {}

        public function get($name) {
            if ($name !== 'game_classdata_hash') {
                throw new LogicException('Unexpected fixture setting');
            }
            return $this->hash;
        }
    };

    $game = (new ReflectionClass(game::class))->newInstanceWithoutConstructor();
    (new ReflectionProperty(game::class, 'game'))->setValue($game, 'dummy');
    return $game->get_primary_classes([], 'english');
}

try {
    templateClasses('');
    throw new LogicException('The uninitialized fixture did not attempt the profile rewrite');
} catch (ProfileWrite) {
    // The negative control reached the same write as the native failed request.
}

if (templateClasses($argv[1]) !== [1 => 'Default']) {
    throw new LogicException('The seeded fixture did not return the template classes');
}
echo "Dummy template looked up its seeded class without a profile write\n";
