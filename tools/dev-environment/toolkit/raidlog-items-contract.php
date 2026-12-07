<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

const SOURCE = '/workspace/';

// The controller, ACL, item reader and Items renderer are real. Only their storage and page output are recorded.
#[AllowDynamicProperties]
abstract class gen_class {
    public static $shortcuts = [];
    public function __get($name) { return registry::fetch($name); }
    public function __destruct() {}
}

class registry {
    public static $services = [];
    public static function fetch($name, $params = []) {
        return self::$services[$name] ??= $name === 'item' ? new rli_item() : throw new LogicException('Missing fixture service');
    }
    public static function register($name, $params = []) {
        return $name === 'rli_import' ? new rli_import() : self::fetch($name, $params);
    }
}

class FixturePage extends RuntimeException {}
class hdropdown {
    public function __construct(private $name, $options) {
        if ($name === 'loots[999][raid]') {
            expect($options['options'] === [1 => 'Fixture raid'] && $options['value'] === '',
                   'Blank loot row changed the draft raid choices or default');
        }
    }
    public function output() { return '<select name="' . $this->name . '"></select>'; }
}

function expect($condition, $failure) {
    if (!$condition) {
        throw new LogicException($failure);
    }
}

function bootstrapItemsFixture() {
    define('DEBUG', 0);
    define('ANONYMOUS', 0);
    foreach (['core/core.functions.php', 'core/page_generic.class.php', 'core/user.class.php', 'core/acl.class.php',
              'core/data_handler/plus_datahandler.class.php',
              'core/data_handler/includes/modules/read/pdh_r_generic.class.php',
              'core/data_handler/includes/modules/read/item/pdh_r_item.class.php',
              'plugins/raidlogimport/includes/rli_parse.class.php',
              'plugins/raidlogimport/includes/rli_item.class.php'] as $file) {
        require SOURCE . $file;
    }
    $itemReader = new pdh_r_item();
    $pdh = new class extends plus_datahandler {
        public $writes = [];
        public function __construct() {}
        public function process_hook_queue() {}
        public function put($module, $function, $params = []) {
            $this->writes[] = [$module, $function, $params];
            return true;
        }
    };
    (new ReflectionProperty(plus_datahandler::class, 'read_modules'))->setValue(
        $pdh, ['item' => true, 'itempool' => true, 'calendars' => true]
    );
    $template = new class {
        public $js = [];
        public $loots = [];
        public $message;
        public function add_js($code, $type = 'docready') { $this->js[] = $code; }
        public function assign_block_vars($block, $values) { $this->loots[] = $values; }
        public function assign_vars($values) { $this->message = $values['MSG_TEXT'] ?? $this->message; }
        public function assign_var($key, $value) {}
        public function save_state($state) {}
        public function load_state($state) {}
    };
    $acl = new acl();
    $acl->user_permissions = [10 => ['a_raidlogimport_dkp' => 'Y'], 11 => []];
    $acl->user_group_permissions = [10 => [], 11 => []];
    $user = new user();
    $user->id = 10;
    $user->data = ['user_id' => 10];
    $user->objLanguage = new class {
        public function get($language, $key, ...$args) { return $key; }
    };
    registry::$services = [
        'user' => $user, 'unused' => [], 'acl' => $acl, 'pdh_r_item' => $itemReader, 'pdh' => $pdh,
        'tpl' => $template, 'template' => $template, 'SID' => '', 'root_path' => SOURCE,
        'env' => (object) ['phpself' => '/plugins/raidlogimport/admin/dkp.php'],
        'pdl' => new class { public function log(...$args) {} },
        'in' => new class {
            public function exists($key) { return isset($_POST[$key]) || isset($_GET[$key]); }
            public function get($key, $default = '') {
                $value = $_POST + $_GET;
                foreach (explode(':', $key) as $part) {
                    if (!isset($value[$part])) return $default;
                    $value = $value[$part];
                }
                return $value;
            }
            public function getArray($key, $type = '') { return $this->get($key, []); }
        },
        'core' => new class {
            public $header_format = '';
            public $errors = [];
            private $page;
            public function set_vars($values) {
                $this->page = $values['template_file'];
                if (!empty($values['display'])) $this->generate_page();
            }
            public function generate_page() { throw new FixturePage($this->page); }
            public function message(...$args) {}
            public function messages($messages) { $this->errors = array_merge($this->errors, $messages); }
        },
        'rli' => new class {
            public $queuedLoot = [];
            public $reviewError = [];
            public $ignoreDissed = 'disenchanted,bank';
            public $settings = [];
            public function config($name) {
                if ($name === 'ignore_dissed') return $this->ignoreDissed;
                return $this->settings[$name] ?? ['no_del_warn' => true, 'itempool_save' => true,
                        'deactivate_adj' => true][$name] ?? 0;
            }
            public function get_cache_data($name) { return $name === 'progress' ? 'items' : []; }
            public function add_cache_data($name, $data) {}
            public function error_check() { return !empty($this->reviewError); }
            public function get_error() { return $this->reviewError; }
            public function nav($page) {}
            public function check_data() { return registry::fetch('item')->check([]); }
            public function pdh_queue($type, $key, $module, $operation, $params, $links) {
                if ($type === 'items') $this->queuedLoot[] = $params;
            }
            public function process_pdh_queue() { return []; }
            public function flush_cache() {}
        },
        'member' => new class {
            public $name_ids = ['Fixture member' => 19];
            public $writes = 0;
            public $special = [];
            public function display() {}
            public function insert() { ++$this->writes; }
            public function get_for_dropdown($mode) { return $this->name_ids; }
            public function check_special($name) { $this->special[] = $name; }
        },
        'raid' => new class {
            public $raidlist = [1 => 'Fixture raid'];
            public $raidevents = [1 => 2];
            public $rows = [];
            public $attendance = [];
            public function display() {}
            public function raidlist($prepare) {}
            public function add_new($count) {}
            public function get_attendance_raids() { return []; }
            public function get_start_end() { return ['begin' => 123]; }
            public function get_data() { return $this->raidlist; }
            public function insert() {
                $this->rows[] = 1;
                $this->attendance[] = [1, 19];
            }
        },
        'adj' => new class {
            public $writes = 0;
            public function display() {}
            public function insert() { ++$this->writes; }
        },
        'parser' => new class extends rli_parse {
            public $calendarEvent;
            public function parse_string($log, $parser = false) {
                if ($parser === 'eqdkp_raid') {
                    $this->calendarEvent = registry::fetch('in')->get('log', 0);
                    return;
                }
                expect($log === '<raid>café', 'Non-UTF-8 import changed the normalized bytes');
                return parent::parse_string($log, $parser);
            }
        },
        'config' => new class { public function get($name) { return 0; } },
        'pm' => new class { public function get_data($plugin, $key) { return ''; } },
        'pdh_r_itempool' => new class {
            public function get_id_list() { return [3]; }
            public function get_name($id) { return 'Fixture pool'; }
        },
        'pdh_r_calendars' => new class { public function get_type($id) { return ''; } },
    ];
    catalog([]);
}

function lang2tpl() {}

function catalog($rows) {
    $reader = registry::fetch('pdh_r_item');
    (new ReflectionProperty(pdh_r_item::class, 'index'))->setValue($reader, array_keys($rows));
    (new ReflectionProperty(pdh_r_item::class, 'objPagination'))->setValue($reader, new class($rows) {
        public function __construct(private $rows) {}
        public function get($id, $field) { return $this->rows[$id][$field]; }
    });
}

function requestItems($post, $page, $allow = true) {
    $_POST = $post;
    $entry = SOURCE . 'plugins/raidlogimport/admin/dkp.php';
    try {
        if (!class_exists('rli_import', false)) {
            require $entry;
        } else {
            $user = registry::fetch('user');
            $user->id = $allow ? 10 : 11;
            $user->data['user_id'] = $user->id;
            $template = registry::fetch('tpl');
            $template->loots = $template->js = [];
            unset(registry::$services['item']);
            registry::register('rli_import');
        }
    } catch (FixturePage $response) {
        expect($response->getMessage() === $page, 'Unexpected Raid-Log-Import page');
        return;
    }
    throw new LogicException('Raid-Log-Import did not render a page');
}

function suggestions($names, $ids) {
    $source = implode("\n", registry::fetch('tpl')->js);
    expect(stripos($source, '</script') === false, 'A suggestion terminated the script element');
    foreach (['items' => $names, 'itemids' => $ids] as $kind => $expected) {
        expect(preg_match('/var jquiac_' . $kind . ' = (.*);/m', $source, $match) === 1,
               'Missing suggestion list');
        expect(json_decode($match[1], true, 16, JSON_THROW_ON_ERROR) === $expected, 'Incorrect suggestion list');
        expect(str_contains($source, "$('.autocomplete_$kind').autocomplete") &&
               str_contains($source, "source: jquiac_$kind"), 'Incorrect autocomplete binding');
    }
}

$diagnosticSeen = false;
error_reporting(E_ALL);
set_error_handler(static function ($level, $message, $file, $line) use (&$diagnosticSeen) {
    if (!(error_reporting() & $level)) return false;
    echo basename($file) . ':' . $line . ' ' . $message . "\n";
    $diagnosticSeen = true;
    return true;
}, E_WARNING | E_DEPRECATED | E_NOTICE);

requestItems(['checkitem' => 'submit'], 'items.html');
suggestions([], []);
$quoted = 'Fixture "quoted" \\ name </script>';
catalog([
    21 => ['item_name' => $quoted, 'game_itemid' => '42'],
    22 => ['item_name' => $quoted, 'game_itemid' => '84'],
    23 => ['item_name' => 'Second fixture', 'game_itemid' => '42'],
    24 => ['item_name' => 'Second fixture', 'game_itemid' => null],
]);
$loots = [['name' => 'Second fixture', 'member' => 'Fixture member', 'raid' => 1,
           'game_id' => '42', 'itempool' => 3, 'value' => 12.5]];
$post = ['loots' => $loots];
foreach ([['checkitem' => 'submit'], ['save_itempools' => 'submit', 'itempool_save' => [0]]] as $action) {
    requestItems($post + $action, 'items.html');
    suggestions([$quoted, 'Second fixture'], ['42', '84']);
    expect(registry::fetch('tpl')->loots[0]['LOOTDKP'] === '12.50', 'Loot value changed in the form');
}
expect(registry::fetch('pdh')->writes === [['rli_item', 'add', ['42', 2, 3]]], 'Itempool save did not run once');
requestItems($post + ['viewall' => 'submit'], 'viewall.html');
expect(registry::fetch('tpl')->js === [] && registry::fetch('tpl')->loots[0]['LOOTDKP'] === '12.50',
       'Non-form summary changed the loot value or rendered suggestions');

$raid = registry::fetch('raid');
$rli = registry::fetch('rli');
$reviewError = ['title' => 'Fixture error', 'text' => 'Review the selected item', 'color' => 'red'];
$rli->reviewError = ['process' => 'process_items', 'messages' => [$reviewError]];
requestItems($post + ['viewall' => 'submit'], 'items.html');
expect(registry::fetch('core')->errors === [$reviewError], 'Review did not report the item error once');
$rli->reviewError = [];

requestItems($post + ['insert' => 'submit'], 'message.html', false);
expect($raid->rows === [] && $raid->attendance === [] && $rli->queuedLoot === [],
       'The denied route reached the raid, attendance or item writer');
requestItems($post + ['insert' => 'submit'], 'finish.html');
expect($raid->rows === [1] && $raid->attendance === [[1, 19]] && array_column($rli->queuedLoot, 4) === [12.5],
       'The authorized control did not reach the recorders with the original loot value');
$lootAfterSave = $rli->queuedLoot;
requestItems(['checkraid' => 'submit', 'parser' => 'plus_format', 'log' => "<raid>caf\xe9"], 'message.html');
expect(registry::fetch('tpl')->message === 'xml_error', 'Malformed XML did not show the parser error');
expect($raid->rows === [1] && $raid->attendance === [[1, 19]] && $rli->queuedLoot === $lootAfterSave &&
       registry::fetch('member')->writes === 1 && registry::fetch('adj')->writes === 0 &&
       registry::fetch('pdh')->writes === [['rli_item', 'add', ['42', 2, 3]]],
       'Malformed XML changed an existing record');

$valid = new SimpleXMLElement('<raidlog><raiddata><zones><zone><name>Fixture raid</name>' .
    '<enter>1796585280</enter><leave>1796588880</leave></zone></zones><bosskills/>' .
    '<members><member><name>Fixture member</name><times><time>1796585280</time></times></member></members>' .
    '<items/></raiddata></raidlog>');
expect(plus_format::check($valid)[1] === true, 'Structured no-loot XML failed validation');
unset($valid->raiddata->zones->zone->name);
expect(plus_format::check($valid)[1] === false, 'Structured XML accepted a missing zone name');

$rli->ignoreDissed = null;
requestItems(['checkitem' => 'submit'], 'items.html');
expect(registry::fetch('member')->special === ['disenchanted', 'bank'],
       'The default optional recipients changed');

$_GET = ['checkraid' => 'submit', 'parser' => 'eqdkp_raid', 'log' => 17];
requestItems([], 'raids.html');
expect(registry::fetch('parser')->calendarEvent === 17, 'Calendar handoff lost the selected event');
$_GET = [];

require SOURCE . 'plugins/raidlogimport/includes/rli_raid.class.php';
require SOURCE . 'plugins/raidlogimport/includes/rli_member.class.php';
$realRaid = registry::$services['raid'] = new rli_raid();
$rli->settings = ['attendance_raid' => 1, 'attendance_begin' => 5, 'attendance_time' => 300, 'member_raid' => 50];
$join = 1796585280;
$realRaid->add_zone('Fixture raid', $join, $join + 3600);
$realRaid->create();
$times = [['join' => $join + 600, 'leave' => $join + 3600, 'standby' => false]];
$realMember = (new ReflectionClass(rli_member::class))->newInstanceWithoutConstructor();
$members = new ReflectionProperty(rli_member::class, 'members');
$members->setValue($realMember, [['times' => $times]]);
(new ReflectionMethod(rli_member::class, 'create_memberraids'))->invoke($realMember);
$lateDefault = $members->getValue($realMember)[0]['raid_list'];

$rli->settings = ['raidcount' => 1, 'member_raid' => 50];
$realRaid->reset();
$realRaid->add_zone('Fixture raid', $join, $join + 3600);
$realRaid->create();
$hourlyRows = count($realRaid->get_data());
expect($lateDefault === [1, 0] && $hourlyRows === 1,
       'Legacy late-member start selection or the whole-hour slice failed');
expect($realRaid->get_memberraids($times) === [1], 'Whole-hour attendance changed');

require SOURCE . 'core/data_handler/includes/modules/write/pdh_w_generic.class.php';
require SOURCE . 'core/data_handler/includes/modules/write/member/pdh_w_member.class.php';
require SOURCE . 'core/logs.class.php';
$writer = new class extends pdh_w_member {
    public $db, $game, $hooks, $logs, $pdh;
    public $audit = [];
    public function __construct() {}
    public function log_insert($tag, $values, $record_id, $record = '', $admin_action = true, $plugin = '', $userid = false) {
        $this->audit[] = [$tag, $values];
    }
};
$writer->pdh = new class {
    public function get($module, $method, $args) {
        return $module === 'roles' ? [] : 0;
    }
    public function enqueue_hook(...$args) {}
    public function process_hook_queue() {}
};
$writer->game = new class { public function get_primary_class($numeric) { return 'class'; } };
$writer->hooks = new class { public function isRegistered($hook) { return false; } };
$writer->logs = (new ReflectionClass(logs::class))->newInstanceWithoutConstructor();
$writer->db = new class {
    public $rows = [];
    public function prepare($sql) {
        return new class($this, str_starts_with($sql, 'INSERT ')) {
            public $insertId;
            private $row;
            public function __construct(private $db, private $inserting) {}
            public function set($row) { $this->row = $row; return $this; }
            public function execute(...$args) {
                if ($this->inserting) $this->insertId = array_push($this->db->rows, $this->row);
                return $this;
            }
        };
    }
};
expect($writer->addorupdate_member(0, ['name' => 'Fixture special', 'profiledata' => '{}']) === 1 &&
       $writer->addorupdate_member(0, ['name' => 'Fixture ordinary', 'status' => 0, 'profiledata' => '{}']) === 2,
       'Member creation failed');
expect(array_column($writer->db->rows, 'member_status') === [1, 0] &&
       array_column(array_column($writer->audit, 1), '{L_STATUS}') === [null, null],
       'Member creation changed stored status or the legacy null audit value');

restore_error_handler();
expect(!$diagnosticSeen, 'Raid-Log-Import emitted PHP diagnostics');
echo "Items form, itempool redisplay, summary, review errors, authorized/denied writes and malformed XML controls passed\n";
