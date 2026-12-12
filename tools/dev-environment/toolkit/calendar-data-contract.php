<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

final class FixtureCalendarStream {
    public $context;
    private $stream;

    public function stream_open($path, $mode, $options, &$openedPath): bool {
        if ($path !== 'http://fixture.invalid/synthetic.ics') {
            return false;
        }
        $this->stream = fopen('php://temp', 'w+b');
        fwrite($this->stream, implode("\r\n", [
            'BEGIN:VCALENDAR',
            'VERSION:2.0',
            'PRODID:-//Synthetic Calendar//EN',
            'BEGIN:VEVENT',
            'UID:timed-synthetic',
            'DTSTAMP:20261001T120000Z',
            'DTSTART;TZID=Europe/Berlin:20261003T123000',
            'DTEND;TZID=Europe/Berlin:20261003T141500',
            'SUMMARY:Málaga & a folded',
            '  summary',
            'DESCRIPTION:One\\nTwo & three\\N<four>',
            'END:VEVENT',
            'BEGIN:VEVENT',
            'UID:all-day-synthetic',
            'DTSTAMP:20261001T120000Z',
            'DTSTART;VALUE=DATE:20261030',
            'DTEND;VALUE=DATE:20261101',
            'SUMMARY:All-day synthetic',
            'END:VEVENT',
            ...($GLOBALS['mode'] === 'incoming-duration' ? [
                'BEGIN:VEVENT',
                'UID:duration-synthetic',
                'DTSTAMP:20261001T120000Z',
                'DTSTART;TZID=Europe/Berlin:20261003T123000',
                'DURATION:PT1H45M',
                'SUMMARY:Duration without explicit end',
                'END:VEVENT',
            ] : []),
            ...($GLOBALS['mode'] === 'incoming-custom-zone' ? [
                'BEGIN:VEVENT',
                'UID:custom-zone-synthetic',
                'DTSTAMP:20261001T120000Z',
                'DTSTART;TZID="Portal Fixture Time":20261002T090000',
                'DTEND;TZID="Portal Fixture Time":20261002T100000',
                'SUMMARY:Feed-defined timezone',
                'END:VEVENT',
                'BEGIN:VTIMEZONE',
                'TZID:Portal Fixture Time',
                'BEGIN:STANDARD',
                'DTSTART:20200101T000000',
                'TZOFFSETFROM:+0530',
                'TZOFFSETTO:+0530',
                'END:STANDARD',
                'END:VTIMEZONE',
            ] : []),
            'END:VCALENDAR',
            '',
        ]));
        rewind($this->stream);
        return true;
    }

    public function stream_read($length): string { return fread($this->stream, $length); }
    public function stream_eof(): bool { return feof($this->stream); }
    public function stream_stat(): array { return fstat($this->stream); }
}

final class FixtureCalendarQuery {
    private array $rows = [42 => 5, 43 => 5, 44 => 6, 45 => 7];

    public function prepare($sql): self { return $this; }
    public function in($ids): self {
        $this->rows = array_filter($this->rows, static fn($calendar) => in_array($calendar, $ids));
        return $this;
    }
    public function addCondition($sql, ...$args): void {}
    public function execute(): self { return $this; }
    public function fetchAssoc(): array|false {
        $id = key($this->rows);
        next($this->rows);
        return $id === null ? false : ['id' => $id];
    }
}

abstract class pdh_r_generic {
    public $db, $time, $user, $pdh, $pdc, $bbcode;
}

class FixtureCalendar {
    public const START = 1791023400;
    public const END = 1791029700;
    public const TITLE = 'Guild’s A & B';
    public const NOTE = 'Synthetic note';
    public int $time = self::START;
    public string $header_format = '';
    public array $data = ['user_id' => -1];
    public array $style = ['style_id' => 11];
    public ?array $raidInvites = null;
    public bool $existingAttendee = false;
    private static string $message;

    public function __construct() {
        $this->data['user_id'] = match ($GLOBALS['mode'] ?? '') {
            'exchange-cross-session' => 77,
            'exchange-reminder', 'exchange-fold', 'exchange-uninvited', 'exchange-denied' => 31,
            default => -1,
        };
        if (str_ends_with($GLOBALS['mode'] ?? '', '-group')) $this->raidInvites = [9, 8];
    }

    public function assign_vars($values): void { self::$message = $values['MSG_TEXT']; }
    public function set_vars($values): void {}
    public function generate_page(): never { exit(self::$message); }

    private function eventReader(): pdh_r_calendar_events {
        require_once '/workspace/core/data_handler/includes/modules/read/calendar_events/pdh_r_calendar_events.class.php';
        $reader = new pdh_r_calendar_events();
        $reader->db = new FixtureCalendarQuery();
        $reader->time = $reader->user = $reader->pdh = $this;
        $reader->events = [
            42 => ['calendar_id' => 5, 'private' => 1, 'creator' => 31],
            43 => ['calendar_id' => 5, 'private' => 1, 'creator' => 67],
            44 => ['calendar_id' => 6, 'private' => 0],
            45 => ['calendar_id' => 7, 'private' => 0],
        ];
        if ($this->raidInvites !== null) {
            $reader->events[42]['creator'] = 67;
            $reader->events[42]['extension'] = ['calendarmode' => 'raid', 'invited_raidgroup' => $this->raidInvites];
            $reader->events[43]['extension'] = ['calendarmode' => 'appointment', 'invited' => [77]];
        }
        return $reader;
    }

    private function raidGroups(): pdh_r_raid_groups_members {
        require_once '/workspace/core/data_handler/includes/modules/read/raid_groups_members/pdh_r_raid_groups_members.class.php';
        $reader = new pdh_r_raid_groups_members();
        $reader->pdh = $this;
        $reader->raid_memberships = [17 => [9 => 0], 18 => [10 => 1]];
        return $reader;
    }

    public function get($key, $field = '', $args = []) {
        return match ($key) {
            'out' => $GLOBALS['mode'] === 'exchange-styles' ? 'styles' : 'icalfeed',
            'styles' => [
                11 => ['template_path' => 'synthetic-current', 'style_name' => 'Current style'],
                12 => ['template_path' => 'synthetic-localized', 'style_name' => 'Málaga'],
            ],
            'module' => 'calendar',
            'key' => match ($GLOBALS['mode']) {
                'exchange-denied' => '',
                'exchange-uninvited' => 'synthetic-uninvited',
                default => 'synthetic-member',
            },
            'type' => $GLOBALS['mode'] === 'exchange-appointments' ? 'appointments' : 'raids',
            'calendars' => match ($field) {
                'feed' => $GLOBALS['mode'] === 'native' ? '' : 'http://fixture.invalid/synthetic.ics',
                'color' => '#ffffff',
                'type' => $args[0] === 7 ? '2' : '1',
                default => $GLOBALS['mode'] === 'exchange-appointments' ? '5,7' : '5',
            },
            'eventid' => 42,
            'event' => self::TITLE,
            'member' => $GLOBALS['mode'] === 'exchange-fold' && $field === 'name' && $args === [17]
                ? 'Mara X' : match ($args[0] ?? 0) { 31 => [17], 77 => [18], default => [] },
            'raid_groups_members' => $this->raidGroups()->{'get_'.$field}(...$args),
            'calendar_events' => match ($field) {
                'id_list' => $this->eventReader()->get_id_list(...$args),
                'data' => ['timestamp_start' => self::START, 'timestamp_end' => self::END,
                    'notes' => self::NOTE, 'extension' => ['raid_eventid' => 12]],
                'private_userperm' => $this->eventReader()->get_private_userperm($args[0],
                    $args[1] ?? (str_ends_with($GLOBALS['mode'], '-denied') ? 77 : 31)),
                'time_start' => match (true) {
                    $args[0] === 45 => strtotime('2026-10-29 23:00Z'),
                    $GLOBALS['mode'] === 'exchange-edited' => self::START + 3600,
                    default => self::START,
                },
                'time_end' => $args[0] === 45 ? strtotime('2026-10-31 23:00Z') : self::END,
                'allday' => $args[0] === 45 ? 1 : 0,
                'extension' => [],
                'calendar_id' => 7,
                'private', 'is_owner', 'is_invited', 'joined_invitation', 'check_operatorperm' => false,
                'creator', 'sharedevent_attendees', 'event_icon' => '',
                'name' => match ($args[0]) {
                    42 => $GLOBALS['mode'] === 'exchange-edited' ? 'Edited fixture raid' : self::TITLE,
                    43 => 'Other private event', 44 => 'Other calendar event',
                    45 => 'Málaga synthetic appointment',
                },
                'notes' => $args[0] === 43 ? 'Other private note' : self::NOTE,
                default => throw new LogicException('Unexpected fixture event field'),
            },
            'server_name' => str_ends_with($GLOBALS['mode'], '-no-host') ? false : 'fixture.invalid',
            'timezone' => 'Europe/Berlin',
            'guildtag' => 'Synthetic',
            'calendar_raid_status' => $GLOBALS['mode'] === 'exchange-fold' ? ['1'] : [],
            'calendar_raids_attendees' => match ($field) {
                'html_status' => in_array($GLOBALS['mode'], ['exchange-reminder', 'exchange-cross-session', 'exchange-fold'], true)
                    && $args === [42, 31, false] ? '1' : '',
                'attendees' => $GLOBALS['mode'] === 'exchange-fold' ? [17 => ['signup_status' => 1]] : null,
                'myattendees' => $this->existingAttendee ? ['member_id' => 17] : null,
                default => null,
            },
            default => '',
        };
    }

    public function check_auth($permission, $die, $viewer = 0): bool {
        return $this->check_pageobject(substr($permission, 3), $die, $viewer);
    }
    public function check_pageobject($page, $die, $viewer): bool {
        return $page === 'calendarevent' && in_array($viewer, [31, 77], true);
    }
    public function getUserIDfromExchangeKey($key): int {
        return match ($key) {
            'synthetic-member' => 31,
            'synthetic-uninvited' => 77,
            default => -1,
        };
    }
    public function newtime($date, $hour, $flag): int { return $date; }
    public function build($page, $title, $id): string { return "/$page/$title-$id"; }
    public function date($format, $time): string { return gmdate($format, $time); }
    public function fromformat($value, $format): int { return 0; }
    public function createRepeatableEvents($time, $days): int { return self::START - 86400; }
    public function lang($key): string {
        if ($key === ['raidevent_raid_status', '1']) return 'Signed up';
        return match ($key) {
            'icalfeed_name' => 'Calendar at %s',
            'icalfeed_description' => 'Synthetic calendar',
            'calendar_page_private' => 'Private event',
            'message_title' => 'Message',
            'calendar_export_statustext' => 'Your status:',
        };
    }
}

final class registry {
    public static ?FixtureCalendar $raid = null;
    public static ?logs $auditLogs = null;
    public static function register($name): FixtureCalendar { return self::$raid ?? new FixtureCalendar(); }
    public static function fetch($name): FixtureCalendar|logs|string|null {
        if ($name === 'logs') return self::$auditLogs;
        if ($GLOBALS['mode'] === 'appointment-form') {
            return match ($name) {
                'config', 'jquery', 'pfh', 'tinyMCE', 'user' => self::$raid,
                'root_path' => self::get_const('root_path'),
                default => null,
            };
        }
        return self::register($name);
    }
    public static function get_const($name): string {
        return match ($name) {
            'root_path' => '/workspace/',
            'dbhost' => 'fixture-db',
            'dbport' => '3306',
            'dbname' => 'fixture',
            'table_prefix' => $GLOBALS['mode'] === 'exchange-other-installation' ? 'other_' : 'fixture_',
            default => '/',
        };
    }
}

class pageobject {
    public $root_path = '/workspace/';
    public $url_id = 42;
    public $in, $time, $pdh, $config, $user, $routing;
    public $acl, $bbcode, $comments, $core, $env, $game, $hooks, $jquery, $social, $tpl;
    public $strPath = '/raid', $SID = '?', $server_path = '/', $simple_head = '';

    public function __construct() {
        $this->in = $this->time = $this->pdh = $this->config = $this->user = $this->routing = $this->user ?? new FixtureCalendar();
    }

    protected function process(): void { $this->display(); }
    protected function CSRFGetToken($action): string { return 'synthetic'; }
    public function set_vars($values): void { $this->tpl->set_vars($values); }
}

$mode = $argv[1];
date_default_timezone_set('UTC');
if (in_array($mode, ['single-no-host', 'exchange-no-host'], true)) {
    unset($_SERVER['HTTP_HOST'], $_SERVER['SERVER_NAME']);
} elseif (str_starts_with($mode, 'single') || str_starts_with($mode, 'exchange')) {
    $_SERVER['HTTP_HOST'] = 'fixture.invalid';
    $_SERVER['SERVER_NAME'] = 'fixture.invalid';
}
if ($mode === 'legacy-cipher') {
    require '/workspace/libraries/aes/AES.class.php';
    $password = str_repeat('0123456789abcdef', 2);
    $text = 'Synthetic calendar — Zürich & Málaga across multiple blocks';
    $ivSuffix = str_repeat("\0", 8);
    $block = openssl_encrypt(substr($password, 0, 16), 'aes-256-ecb', $password,
        OPENSSL_RAW_DATA | OPENSSL_ZERO_PADDING);
    $key = $block . $block;
    $nonce = hex2bin('2301456789abcdef');
    $legacy = base64_encode($nonce . openssl_encrypt($text, 'aes-256-ctr', $key, OPENSSL_RAW_DATA, $nonce . $ivSuffix));
    $wire = base64_decode(AesCtr::encrypt($text, $password, 256), true);
    if (AesCtr::decrypt($legacy, $password, 256) !== $text ||
        strlen($wire) !== strlen($text) + 8 ||
        substr($wire, 8) !== openssl_encrypt($text, 'aes-256-ctr', $key, OPENSSL_RAW_DATA, substr($wire, 0, 8) . $ivSuffix)) {
        throw new LogicException('Calendar cipher changed its legacy wire bytes');
    }
    echo "Calendar cipher preserved legacy wire bytes";
    exit;
}
if ($mode === 'exchange-styles') {
    $_SERVER['HTTP_REFERER'] = 'http://fixture.invalid/index.php?view=article&style=11&page=2';
}
if (str_starts_with($mode, 'exchange')) {
    // exchange.php loads the operator fixture's common.php from its working directory.
    require '/workspace/exchange.php';
    exit;
}

define('EQDKP_INC', true);
require '/workspace/core/core.functions.php';
if ($mode === 'appointment-form') {
    error_reporting(E_ALL);
    require '/workspace/core/pageobjects/editcalendarevent_pageobject.class.php';
    require '/workspace/core/data_handler/includes/modules/read/calendar_raids_templates/pdh_r_calendar_raids_templates.class.php';
    foreach (['hcheckbox', 'hdatepicker', 'hdropdown', 'hiconselect', 'hmultiselect', 'hradio', 'htext', 'hplacepicker',
        'htextarea', 'hbbcodeeditor'] as $widget) {
        require_once "/workspace/core/html/$widget.class.php";
    }
    $fixture = new class extends FixtureCalendar {
        public array $vars = [], $page = [], $multiselects = [], $dates = [];
        public int $templateQueries = 0;
        public bool $templateRead = false;
        private pdh_r_calendar_raids_templates $templates;

        public function __construct() {
            $this->data['user_id'] = 31;
            $this->templates = new pdh_r_calendar_raids_templates();
            $this->templates->pdc = $this->templates->db = $this->templates->pdh = $this;
        }
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'calendar_events' => $field === 'data' ? [
                    'name' => self::TITLE, 'notes' => self::NOTE, 'private' => 1, 'allday' => 0, 'calendar_id' => 5,
                    'timestamp_start' => self::START, 'timestamp_end' => self::END, 'repeating' => 0,
                    'extension' => ['invited' => [77], 'location' => 'Fixture hall'],
                ] : [],
                'calendar_raids_templates' => $this->templates->init() ? $this->templates->get_dropdowndata() : [],
                'calendars' => $field === 'data' ? [5 => ['restricted' => 0, 'type' => 0, 'name' => 'Synthetic calendar']] : [5],
                'member', 'event', 'roles', 'raid_groups', 'user_groups' => [],
                'user' => [77, 78],
                'debug', 'hookid' => 0,
                'calendar_raid_status' => [0, 1],
                'default_game' => 'synthetic-no-game',
                default => null,
            };
        }
        public function sort($values, $module, $field): array { return $values; }
        public function aget($module, $field, $index, $values): array {
            return $module === 'user' ? [77 => 'Fixture member', 78 => 'Other member'] : [];
        }
        public function get_primary_classes($options): array { return []; }
        public function query($sql): self { ++$this->templateQueries; return $this; }
        public function fetchAssoc(): array|false {
            if ($this->templateRead) return false;
            $this->templateRead = true;
            return ['id' => 9, 'name' => 'Fixture raid template', 'tpldata' => '{}'];
        }
        public function put($key, $value, $ttl): void {}
        public function lang($key): string { return is_array($key) ? 'Fixture status' : $key; }
        public function user_date($stamp): string { return gmdate('Y-m-d H:i', $stamp); }
        public function build($page, $title = '', $id = 0): string { return parent::build($page, $title, $id); }
        public function FolderPath($folder, $type, $absolute = ''): string { return getcwd(); }
        public function Dialog($id, $title, $options): void {}
        public function MultiSelect($name, $rows, $values, $options): void { $this->multiselects[$name] = $options; }
        public function Calendar($name, $value, $link, $options): void { $this->dates[$name] = [$value, $options]; }
        public function editor_bbcode(): void {}
        public function placepicker($id, $withmap, $returnJS): void {}
        public function assign_block_vars($name, $values): void {}
        public function assign_vars($values): void { $this->vars = $values; }
        public function set_vars($values): void { $this->page = $values; }
    };
    registry::$raid = $fixture;
    $page = (new ReflectionClass(editcalendarevent_pageobject::class))->newInstanceWithoutConstructor();
    $page->in = $page->time = $page->pdh = $page->config = $page->user = $page->routing = $fixture;
    $page->core = $page->game = $page->jquery = $page->tpl = $fixture;
    $page->display();
    $vars = $fixture->vars;
    if ($fixture->page['template_file'] !== 'calendar/addevent.html' || !$vars['IS_EDIT'] ||
        $vars['EVENT_ID'] !== 42 || $vars['EVENTNAME'] !== FixtureCalendar::TITLE ||
        !str_contains($vars['CB_PRIVATE'], 'checked="checked"') || str_contains($vars['CB_ALLDAY'], 'checked="checked"') ||
        !str_contains($vars['DR_SHARE_USERS'], "value='77' selected=\"selected\"") ||
        str_contains($vars['DR_SHARE_USERS'], "value='78' selected=\"selected\"") ||
        !str_contains($vars['DR_TEMPLATE'], 'Fixture raid template') || $fixture->templateQueries !== 1 ||
        !str_contains($vars['BBCODE_NOTE'], 'class="mceEditor_bbcode"') || !str_contains($vars['BBCODE_NOTE'], FixtureCalendar::NOTE) ||
        !str_contains($vars['LP_LOCATION'], 'value="Fixture hall"') || !str_contains($vars['DR_ICONSELECT'], 'data-image-src=') ||
        $fixture->multiselects['invited']['filter'] !== true ||
        !str_contains($fixture->multiselects['invited']['clickfunc'], 'invited_usergroup') ||
        !str_contains($fixture->multiselects['invited_usergroup']['clickfunc'], '#invited') ||
        $fixture->dates['startdate'][0] !== gmdate('Y-m-d H:i', FixtureCalendar::START) ||
        !str_contains($fixture->dates['startdate'][1]['onselect'], 'cal_enddate')) {
        throw new LogicException('Native appointment form lost its saved values or widget options');
    }
    echo 'Native appointment form preserved its private fields, widgets and raid templates';
    exit;
}
if (str_starts_with($mode, 'appointment-edit-')) {
    abstract class gen_class {}
    require '/workspace/core/notifications.class.php';
    require '/workspace/core/pageobjects/editcalendarevent_pageobject.class.php';
    $fixture = new class($mode === 'appointment-edit-saved') extends FixtureCalendar {
        public int $id = 31;
        public array $notices = [];
        public array $saved = [32];
        private array $cached = [32];
        public int $attempts = 0;
        public function __construct(private bool $ok) {}
        public function getArray($key, $filter): array { return $key === 'invited' ? [32, 77, 78] : []; }
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'eventname' => 'Private fixture appointment', 'private' => 1, 'calendar_id' => 5,
                'calendar_events' => match ($field) {
                    'extension' => isset($args[1]) ? $this->cached : ['invited' => $this->cached],
                    'data' => ['private' => 1], 'name' => 'Private fixture appointment', 'creator' => 'Fixture editor',
                    'time_start' => self::START, 'private_userperm' => in_array($args[1], $this->cached, true),
                },
                'articles' => $args === ['calendarevent', 77],
                'user' => match ($field) { 'notification_abo' => true, 'notification_settings' => [] },
                default => $field,
            };
        }
        public function put($module, $action, $args) {
            if ($module === 'calendar_events' && $action === 'update_cevents') {
                ++$this->attempts;
                if ($this->ok) $this->saved = $args[9]['invited'];
                return $this->ok;
            }
            if ($module === 'notifications' && $action === 'add') {
                $this->notices[] = [$args[0], $args[1], $args[3], $this->cached];
                return 71;
            }
            throw new LogicException('Unexpected fixture write');
        }
        public function process_hook_queue(): void { $this->cached = $this->saved; }
        public function date_for_user($user, $time, $format): string { return 'Fixture date'; }
        public function exists($key): bool { return $key === 'simple_head'; }
        public function add_js($js): void {}
        public function message($text, $title, $style): void {}
        public function lang($key): string { return $key; }
    };
    $notifications = new class extends notifications {
        public $user, $pdh;
        public function __construct() {}
    };
    $notifications->user = $notifications->pdh = $fixture;
    $page = new class extends editcalendarevent_pageobject {
        public $ntfy;
        public function __construct() {}
    };
    $page->in = $page->time = $page->pdh = $page->user = $page->tpl = $page->routing = $page->core = $fixture;
    $page->ntfy = $notifications;
    $page->update();
    $saved = $mode === 'appointment-edit-saved';
    if ($fixture->attempts !== 1 || $fixture->saved !== ($saved ? [32, 77, 78] : [32]) ||
        $fixture->notices !== ($saved ? [['calendarevent_invitation', 77, 42, [32, 77, 78]]] : [])) {
        throw new LogicException('Appointment edit did not deliver only to the newly persisted eligible invitee');
    }
    echo 'Appointment edit invitation policy preserved';
    exit;
}
if ($mode === 'invited-raid-groups') {
    $fixture = new FixtureCalendar();
    $fixture->raidInvites = [8, 9];
    $gate = static fn($viewer) => $fixture->get('calendar_events', 'private_userperm', [42, $viewer]);
    $laterGroup = $gate(31);
    $uninvited = $gate(77);
    $appointment = $fixture->get('calendar_events', 'private_userperm', [43, 77]);
    $fixture->raidInvites = [9, 8];
    $firstGroup = $gate(31);
    $fixture->raidInvites = [];
    $empty = $gate(31);
    $fixture->existingAttendee = true;
    echo json_encode([$laterGroup, $gate(67), $empty, $uninvited, $appointment, $gate(31), $firstGroup], JSON_THROW_ON_ERROR);
    exit;
}
if ($mode === 'attendee-writer') {
    error_reporting(E_ALL);
    abstract class gen_class { public $db, $time, $pdh, $logs, $user; }
    require '/workspace/core/logs.class.php';
    require '/workspace/core/data_handler/includes/modules/read/logs/pdh_r_logs.class.php';
    require '/workspace/core/data_handler/includes/modules/write/pdh_w_generic.class.php';
    require '/workspace/core/data_handler/includes/modules/write/calendar_raids_attendees/pdh_w_calendar_raids_attendees.class.php';
    require '/workspace/core/data_handler/includes/modules/read/calendar_raids_attendees/pdh_r_calendar_raids_attendees.class.php';
    require '/workspace/core/data_handler/includes/modules/read/roles/pdh_r_roles.class.php';
    $query = new class {
        public array $row = [];
        public bool $reject = false;
        public int $insertId = 51;
        private string $sql;
        private array $values;
        public function prepare($sql): self { $this->sql = $sql; return $this; }
        public function set($values): self { $this->values = $values; return $this; }
        public function execute(...$keys): self|false {
            if ($this->reject) return false;
            if ($this->sql === 'INSERT INTO __calendar_raid_attendees :p' && !$keys && !$this->row) {
                $this->row = $this->values;
            } elseif (str_starts_with($this->sql, 'UPDATE __calendar_raid_attendees') && $keys === [17, 42]) {
                $this->row = $this->values + $this->row;
            } else {
                throw new LogicException('Unexpected attendance write');
            }
            return $this;
        }
    };
    $reader = new pdh_r_calendar_raids_attendees();
    $writer = new class extends pdh_w_calendar_raids_attendees {
        public array $audit = [];
        public function __construct() {}
        public function log_insert($tag, $values, $record_id, $record='', $admin_action=true, $plugin='', $userid=false) {
            $this->audit[] = [$tag, $values, $record_id];
        }
    };
    $writer->db = $query;
    $writer->time = new FixtureCalendar();
    $writer->logs = (new ReflectionClass(logs::class))->newInstanceWithoutConstructor();
    $roles = new pdh_r_roles();
    $roles->pdc = new class {
        public function get($key): array {
            $names = [2 => 'Fixture role 2', 3 => 'Fixture role 3'];
            return $key === 'pdh_roles_table.roles_id' ? $names : array_map(static fn($name) => ['name' => $name], $names);
        }
    };
    $roles->init();
    $writer->pdh = $reader->pdh = new class($reader, $roles) {
        public array $hooks = [];
        public function __construct(private pdh_r_calendar_raids_attendees $reader, private pdh_r_roles $roles) {}
        public function get($module, $field, $args) {
            return match ([$module, $field]) {
                ['member', 'connection_id'] => [17], ['member', 'name'] => 'Fixture member',
                ['calendar_events', 'name'] => 'Fixture raid', ['raid_groups_members', 'memberships'] => [9],
                ['roles', 'name'] => $this->roles->get_name(...$args),
                ['calendar_raids_attendees', 'note'], ['calendar_raids_attendees', 'status'],
                ['calendar_raids_attendees', 'role'] => $this->reader->{'get_'.$field}(...$args),
            };
        }
        public function enqueue_hook($hook, $args): void { $this->hooks[] = [$hook, $args]; }
    };
    $insert = $writer->update_status(42, 17, 2, 1, 0, 0, FixtureCalendar::NOTE);
    $cache = new ReflectionProperty(pdh_r_calendar_raids_attendees::class, 'attendees');
    $cache->setValue($reader, [42 => [17 => $query->row]]);
    $visible = $reader->get_myattendees(42, 31);
    if ($insert !== 51 || $visible['member_id'] !== 17 || $visible['calendar_events_id'] !== 42 ||
        $visible['signup_status'] !== 1 || $visible['member_role'] !== 2 || $visible['raidgroup'] !== 9 ||
        $visible['note'] !== FixtureCalendar::NOTE || $visible['timestamp_signup'] !== FixtureCalendar::START) {
        throw new LogicException('First signup did not persist the expected readable attendance row');
    }
    $update = $writer->update_status(42, 17, 2, 2, 9, 17);
    $cache->setValue($reader, [42 => [17 => $query->row]]);
    $visible = $reader->get_myattendees(42, 31);
    if ($update !== 0 || $visible['signup_status'] !== 2 || $visible['note'] !== FixtureCalendar::NOTE ||
        count($writer->audit) !== 2 || $writer->audit[1][1]['{L_MEMBER}'] !== 'Fixture member' ||
        $writer->pdh->hooks !== array_fill(0, 2, ['calendar_raid_attendees_update', [42]])) {
        throw new LogicException('Updating the existing signup changed its readback, audit or refresh behavior');
    }
    $prior = $query->row;
    $writer->time->time += 60;
    $repeat = $writer->update_status(42, 17, 2, 2, 9, 17, FixtureCalendar::NOTE);
    $prior['timestamp_change'] = $writer->time->time;
    $cache->setValue($reader, [42 => [17 => $query->row]]);
    if ($repeat !== 0 || $reader->get_myattendees(42, 31) !== $prior ||
        $writer->audit[2] !== ['calendar_log_charchanged', ['{L_MEMBER}' => 'Fixture member'], 42] ||
        $writer->pdh->hooks !== array_fill(0, 3, ['calendar_raid_attendees_update', [42]])) {
        throw new LogicException('Repeating the same signup changed its write, member-only audit or refresh behavior');
    }
    $prior = $query->row;
    $query->reject = true;
    $failedInsert = $writer->update_status(42, 17, 2, 1, 0, 0, FixtureCalendar::NOTE);
    $failedUpdate = $writer->update_status(42, 17, 2, 1, 9, 17);
    if ($failedInsert !== false || $failedUpdate !== false || $query->row !== $prior ||
        count($writer->audit) !== 3 || count($writer->pdh->hooks) !== 3) {
        throw new LogicException('Rejected attendance writes must leave rows, audit and refresh queue unchanged');
    }
    require '/workspace/libraries/dbal/dbal.class.php';
    require '/workspace/libraries/dbal/mysqli.dbal.class.php';
    $connection = new class extends mysqli {
        public int $attempts = 0;
        public function __construct() {}
        public function real_escape_string(string $string): string { return addslashes($string); }
        public function query(string $query, int $result_mode = MYSQLI_STORE_RESULT): mysqli_result|bool {
            ++$this->attempts;
            throw new mysqli_sql_exception('Controlled statement rejection', 1062);
        }
    };
    $writer->db = new class($connection) {
        public function __construct(private mysqli $connection) {}
        public function prepare($sql): DB_Mysqli_Statement {
            $statement = new class($this->connection) extends DB_Mysqli_Statement {
                public function __construct($connection) {
                    $this->resConnection = $connection;
                    $this->strTablePrefix = 'fixture_';
                    $this->strDebugPrefix = '';
                    $this->objLogger = new class { public function log(...$args): void {} };
                }
            };
            return $statement->prepare($sql);
        }
    };
    $strictDB = $writer->db;
    $diagnostic = tempnam(getcwd(), 'attendance-');
    ini_set('error_log', $diagnostic);
    $rejectedInsert = $writer->update_status(42, 17, 2, 1, 0, 0, FixtureCalendar::NOTE);
    $rejectedUpdate = $writer->update_status(42, 17, 2, 1, 9, 17);
    if ($rejectedInsert !== false || $rejectedUpdate !== false || $connection->attempts !== 2 ||
        count($writer->audit) !== 3 || count($writer->pdh->hooks) !== 3) {
        throw new LogicException('Strict MySQLi rejection must keep the failed-write contract');
    }

    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    $fixture = new class($writer) extends FixtureCalendar {
        public int $id = 31, $flushes = 0;
        public function __construct(private pdh_w_calendar_raids_attendees $writer) {}
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'member_id', 'subscribed_member_id' => 17,
                'signup_status' => 2, 'signupnote' => 'Updated synthetic note', 'member_role' => 3,
                'calendar_events' => $field === 'data'
                    ? ['closed' => 0, 'extension' => ['calendarmode' => 'raid', 'raidmode' => 'role']]
                    : parent::get($key, $field, $args),
                'calendar_raids_attendees' => match ($field) {
                    'myattendees' => ['member_id' => 17], 'in_db' => true,
                    default => $this->writer->pdh->get($key, $field, $args),
                },
                'member' => $this->writer->pdh->get($key, $field, $args),
            };
        }
        public function lang($key): string { return $key; }
        public function put($module, $action, $args) { return $this->writer->$action(...$args); }
        public function process_hook_queue(): void { ++$this->flushes; }
    };
    $page = new class extends calendarevent_pageobject {
        public function __construct() {}
        public function display($mssg = false) { throw new LogicException('Same-status edit changed its response path'); }
    };
    $page->in = $page->pdh = $page->user = $fixture;
    if ($page->update_status() !== false || $connection->attempts !== 4 || $query->row !== $prior ||
        count($writer->audit) !== 3 || count($writer->pdh->hooks) !== 3 || $fixture->flushes !== 0) {
        throw new LogicException('Strict rejection of a same-status edit must leave rows, audits and refreshes unchanged');
    }

    $writer->db = $query;
    $query->reject = false;
    $result = $page->update_status();
    $expectedRow = array_replace($prior, ['note' => 'Updated synthetic note', 'member_role' => 3]);
    $savedRow = $query->row;
    ksort($expectedRow);
    ksort($savedRow);
    if ($result !== false || $savedRow !== $expectedRow ||
        array_column(array_slice($writer->audit, 3), 0) !== ['calendar_log_updatednote', 'calendar_log_updatedrole'] ||
        $writer->pdh->hooks !== array_fill(0, 5, ['calendar_raid_attendees_update', [42]]) || $fixture->flushes !== 2) {
        throw new LogicException('Successful same-status note and role changes must keep their audits and refreshes');
    }
    $privateLog = file_get_contents($diagnostic);
    unlink($diagnostic);
    if (preg_replace('/^\[[^\r\n]+?\] /m', '', $privateLog) !==
        "Calendar attendance update_status rejected (MySQLi code 1062)\n".
        "Calendar attendance update_status rejected (MySQLi code 1062)\n".
        "Calendar attendance update_note rejected (MySQLi code 1062)\n".
        "Calendar attendance update_role rejected (MySQLi code 1062)\n") {
        throw new LogicException('Strict attendance rejection lacks the expected sanitized private diagnostic');
    }
    $roleAudit = static fn($old) => ['calendar_log_updatedrole', [
        '{L_ROLE}' => ['old' => $old, 'new' => 'Fixture role 3', 'flag' => 0], '{L_MEMBER}' => 'Fixture member',
    ], 42];
    if ($writer->audit[4] !== $roleAudit('Fixture role 2') ||
        $roles->get_roles_dropdown() !== [2 => 'Fixture role 2', 3 => 'Fixture role 3']) {
        throw new LogicException('Valid role change must use the current names without changing the offered roles');
    }

    $query->row['member_role'] = 21;
    $cache->setValue($reader, [42 => [17 => $query->row]]);
    $result = $page->update_status();
    $cache->setValue($reader, [42 => [17 => $query->row]]);
    $savedRow = $reader->get_myattendees(42, 31);
    ksort($savedRow);
    if ($result !== false || $savedRow !== $expectedRow || array_slice($writer->audit, 5) !== [$roleAudit(null)] ||
        count($writer->pdh->hooks) !== 6 || $fixture->flushes !== 3) {
        throw new LogicException('Replacing a retired role must save the offered role and audit the missing old label');
    }
    registry::$auditLogs = $writer->logs;
    $writer->logs->user = $fixture;
    $auditReader = new pdh_r_logs();
    $auditReader->user = $fixture;
    $logRows = [
        $writer->audit[4][1],
        $writer->audit[5][1],
        $writer->logs->diff(false, ['note' => null], ['note' => '{L_NOTE}']),
    ];
    (new ReflectionProperty(pdh_r_logs::class, 'objPagination'))->setValue($auditReader, new class($logRows) {
        public function __construct(private array $rows) {}
        public function get($id, $column): string { return serialize($this->rows[$id]); }
    });
    $ordinaryAudit = $auditReader->get_html_value(0);
    $retiredAudit = $auditReader->get_html_value(1);
    $emptyNoteAudit = $auditReader->get_html_value(2);
    if (!str_contains($ordinaryAudit, '>Fixture role 2</td><td class="log-comp-pre">Fixture role 3</td>') ||
        !str_contains($retiredAudit, 'word-break: break-word;"></td><td class="log-comp-pre">Fixture role 3</td>') ||
        !str_contains($emptyNoteAudit, '>note:</td><td></td>')) {
        throw new LogicException('Audit detail must render existing labels and leave SQL NULL text blank');
    }
    echo 'Production attendee writer preserved status and native same-status edits with audited success and bounded rejection';
    exit;
}
if ($mode === 'raid-logs') {
    error_reporting(E_ALL);
    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    $fixture = new class extends FixtureCalendar {
        public array $vars = [];
        public int $eventReads = 0;
        public function __construct() { $this->raidInvites = [9]; }
        public function check_auth($permission, $die, $viewer = 0): bool {
            if ($die) throw new LogicException('Authorized log viewer reached the denial path');
            return $permission === 'a_logs_view';
        }
        public function get($key, $field = '', $args = []) {
            if ($key === 'logs') {
                if ($field !== 'filtered_id_list' || $args !== ['calendar', false, false, false, false, false, false, false, false, 42]) {
                    throw new LogicException('Raid log handler lost its event filter');
                }
                return [71, 72];
            }
            if ($key === 'calendar_events' && $field === 'private_userperm') {
                return parent::get($key, $field, [$args[0], $this->data['user_id']]);
            }
            if ($key === 'calendar_events' && $field === 'data') ++$this->eventReads;
            return match ($key) {
                'event' => 'Fixture raid 100%', 'start' => 0,
                default => parent::get($key, $field, $args),
            };
        }
        public function user_date($stamp): string { return gmdate('H:i', $stamp); }
        public function lang($key): string { return $key === 'view_logs' ? 'View Logs' : 'Calendar: %s'; }
        public function assign_vars($values): void { $this->vars += $values; }
        public function set_vars($values): void { $this->assign_vars($values); }
    };
    $page = new class extends calendarevent_pageobject {
        public function __construct() {}
        public function get_hptt($settings, $full, $filtered, $subs, $cache = '', $sort = 'sort') {
            if ($settings['name'] !== 'hptt_managelogs_actions' || $full !== [71, 72] || $filtered !== $full ||
                ($subs['%link_url%'] ?? '') !== '/workspace/manage_logs.php') {
                throw new LogicException('Raid log table lost its rows or link context');
            }
            return new class {
                public function setPageRef($path): void {
                    if ($path !== '/raid') throw new LogicException('Unexpected raid log page reference');
                }
                public function get_html_table($sort, $suffix): string {
                    if ($suffix !== '&amp;start=0&logs&eventid=42&simple_head=true') {
                        throw new LogicException('Raid log links lost their dialog scope');
                    }
                    return '<tr><td>Fixture log 71</td></tr><tr><td>Fixture log 72</td></tr>';
                }
                public function get_column_count(): int { return 4; }
            };
        }
    };
    $page->in = $page->user = $page->pdh = $page->time = $page->tpl = $page->core = $fixture;
    foreach ([31 => 'Fixture raid 100%, 10:30 10:30', 77 => 'View Logs'] as $viewer => $title) {
        $fixture->data['user_id'] = $viewer;
        $fixture->vars = [];
        $fixture->eventReads = 0;
        $page->display_logs();
        $vars = $fixture->vars;
        if ($vars['LOGS_LIST'] !== '<tr><td>Fixture log 71</td></tr><tr><td>Fixture log 72</td></tr>' ||
            $vars['LOGS_PAGINATION'] !== '' || $vars['HPTT_LOGS_COUNT'] !== 4 || $vars['S_COMMENTS'] ||
            $vars['template_file'] !== 'calendar/viewlogs.html') {
            throw new LogicException('Raid log dialog lost its audit-scoped table');
        }
        if ($vars['page_title'] !== $title || $fixture->eventReads !== ($viewer === 31 ? 1 : 0)) {
            throw new LogicException('Raid log title must follow existing private-event eligibility without changing audit access');
        }
    }
    echo 'Native raid log handler preserved audit-scoped rows and gated the event title';
    exit;
}
if ($mode === 'moderator-add-unsigned') {
    abstract class gen_class {}
    require '/workspace/core/data_handler/includes/modules/write/pdh_w_generic.class.php';
    require '/workspace/core/data_handler/includes/modules/write/calendar_raids_attendees/pdh_w_calendar_raids_attendees.class.php';
    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    $writer = new class extends pdh_w_calendar_raids_attendees {
        public $pdh, $user;
        public array $attempts = [];
        public function __construct() {}
        public function update_status($eventid, $memberid, $memberrole='', $signupstatus='', $raidgroup=0, $signed_memberid=0, $note='', $signedbyadmin=0) {
            $this->attempts[] = func_get_args();
            return $memberid === 17 ? 51 : false;
        }
    };
    $fixture = new class($writer) extends FixtureCalendar {
        public array $notices = [];
        public int $flushes = 0;
        public function __construct(private pdh_w_calendar_raids_attendees $writer) {}
        public function check_auth($permission, $die, $viewer = 0): bool { return $permission === 'a_cal_revent_conf'; }
        public function getArray($key, $filter): array { return $key === 'memberid' ? [17, 18] : [17 => 2, 18 => 3]; }
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'notsigned_raidstatus' => 1,
                'calendar_raids_attendees' => false,
                'calendar_events' => $field === 'extension' ? ['raid_eventid' => 12] : self::START,
                'event' => 'Fixture raid 100%',
                'member' => [17 => 77, 18 => 78][$args[0]],
            };
        }
        public function put($module, $action, $args) { return $this->writer->$action(...$args); }
        public function enqueue_hook($hook, $args): void {}
        public function process_hook_queue(): void { ++$this->flushes; }
        public function lang($key): string { return is_array($key) ? 'Signed up' : 'Fixture moderator note'; }
        public function date_for_user($user, $time, $format): string { return 'Fixture date'; }
        public function add($type, $key, $text, $link, $recipient, $title): void {
            $this->notices[] = [$type, $key, $text, $recipient, $title];
        }
    };
    $writer->pdh = $writer->user = $fixture;
    $page = new class extends calendarevent_pageobject {
        public $ntfy, $controller_path_plain = '/', $page_path = 'raid';
        public function __construct() {}
    };
    $page->in = $page->pdh = $page->user = $page->time = $page->ntfy = $fixture;
    $page->add_notsigned_chars();
    if ($writer->attempts !== [
        [42, 17, 2, 1, 0, 0, 'Fixture moderator note', 1], [42, 18, 3, 1, 0, 0, 'Fixture moderator note', 1],
    ] || $fixture->flushes !== 1 || $fixture->notices !== [
        ['calendarevent_mod_statuschange', '42_17', 'Signed up', 77, 'Fixture raid 100%, Fixture date'],
    ]) {
        throw new LogicException('Moderator adds must notify only the accepted attendance write');
    }
    echo 'Native moderator batch notified only the accepted attendance write';
    exit;
}
if (str_starts_with($mode, 'dragdrop-')) {
    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    $guest = $mode === 'dragdrop-guest';
    $fixture = new class($guest) {
        public array $writes = [], $notices = [];
        public int $flushes = 0;
        public function __construct(private bool $guest) {}
        public function check_auth($permission, $die): bool { return $permission === 'a_cal_revent_conf'; }
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'classid' => 3, 'attendeeid' => 17, 'newroleclass' => 2, 'newstatus' => 1,
                'isguest' => $this->guest ? 'true' : 'false',
                'calendar_events' => $field === 'extension' ? ['raidmode' => 'role', 'raid_eventid' => 12] : FixtureCalendar::START,
                'calendar_raids_attendees' => 9, 'event' => '%s', 'member' => 77,
            };
        }
        public function put($module, $action, $values): ?int {
            $this->writes[] = [$module, $action, $values];
            return $this->guest ? null : 0;
        }
        public function lang($key): string { return 'Fixture'; }
        public function date_for_user($user, $time, $format): string { return 'Fixture date'; }
        public function add($type, $key, $name, $link, $recipient, $title): void {
            $this->notices[] = [$type, $key, $recipient];
        }
        public function process_hook_queue(): void { ++$this->flushes; }
    };
    $page = new class extends calendarevent_pageobject {
        public $in, $pdh, $user, $time, $ntfy, $url_id = 42, $controller_path_plain = '/', $page_path = 'raid', $SID = '';
        public function __construct() {}
    };
    $page->in = $page->pdh = $page->user = $page->time = $page->ntfy = $fixture;
    register_shutdown_function(static function () use ($fixture, $guest) {
        $write = $guest ? ['calendar_raids_guests', 'dragdrop_update', [17, 2, 1]]
            : ['calendar_raids_attendees', 'update_status', [42, 17, 2, 1, 9, 17]];
        $notices = !$guest ? [['calendarevent_mod_statuschange', '42_17', 77]] : [];
        if ($fixture->writes !== [$write] || $fixture->notices !== $notices || $fixture->flushes !== 1) {
            throw new LogicException('Ordinary drag and drop changed its recorded effects');
        }
    });
    $page->perform_dragndrop();
}
if (str_starts_with($mode, 'signup-')) {
    require '/workspace/core/pageobjects/calendar_pageobject.class.php';
    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    $fixture = new class($mode) extends FixtureCalendar {
        public int $id = 31;
        public array $writes = [];
        public array $notifications = [];
        public array $messages = [];
        public int $flushes = 0;
        public function __construct(private string $mode) {
            $this->time = self::START - 7200;
            $this->data['user_id'] = $this->id;
            if ($mode === 'signup-single-group') $this->raidInvites = [9, 8];
        }
        public function getArray($key, $filter): array {
            return $this->mode === 'signup-bulk-mixed' ? [43, 42] : [42];
        }
        public function get($key, $field = '', $args = []) {
            return match ($key) {
                'member_id' => 17,
                'member_signupstatus', 'signup_status' => 1,
                'member_note', 'signupnote' => self::NOTE,
                'member' => match ($field) {
                    'connection_id' => match ($this->mode) {
                        'signup-unlinked' => false,
                        'signup-outside-scope' => [18],
                        default => [17],
                    },
                    'userid' => $args === [[52]] ? [19] : false,
                    'name' => 'Fixture member',
                    'defaultrole' => in_array($this->mode, ['signup-unlinked', 'signup-outside-scope'], true)
                        ? throw new LogicException('Character outside the account reached role lookup') : 2,
                },
                'calendar_events' => match ($field) {
                    'private_userperm' => $this->mode === 'signup-single-group'
                        ? parent::get($key, $field, $args) : !str_ends_with($this->mode, '-private') && $args[0] !== 43,
                    'data' => ['timestamp_start' => self::START, 'timestamp_end' => self::END, 'closed' => 0,
                        'extension' => ['raidmode' => 'role', 'raid_eventid' => 12, 'deadlinedate' => 1,
                            'raidleader' => $this->mode === 'signup-single-group' ? [52] : []]],
                    'creatorid' => 23,
                },
                'calendar_raids_attendees' => match ($field) {
                    'myattendees' => str_ends_with($this->mode, '-private') || $args[0] === 43
                        ? throw new LogicException('Private event reached signup data lookup') : null,
                    'status' => '4',
                    'other_user_attendees' => [],
                    'raidgroup' => 0,
                    'in_db' => false,
                },
                'user' => [23, 29],
                'event' => $this->mode === 'signup-single' ? 'Fixture raid 100%' : '',
                'raid_groups_members' => parent::get($key, $field, $args),
                default => 0,
            };
        }
        public function put($module, $action, $values): int|false {
            if (str_ends_with($this->mode, '-private')) throw new LogicException('Denied signup reached the write seam');
            $this->writes[] = [$module, $action, $values];
            return str_ends_with($this->mode, '-failed') ? false : 0;
        }
        public function exists($key): bool { return false; }
        public function process_hook_queue(): void { ++$this->flushes; }
        public function message($text, $title, $style): void { $this->messages[] = $style; }
        public function add($type, $key, $name, $link, $recipients, $title): void {
            if ($this->mode === 'signup-single' && $title !== 'Fixture raid 100%, 10:30 10:30') {
                throw new LogicException('Successful signup notice lost the literal percent in the raid title');
            }
            $this->notifications[] = [$type, $key, array_values($recipients)];
        }
        public function user_date($stamp): string { return gmdate('H:i', $stamp); }
        public function lang($key): string {
            return $key === 'calendar_page_private' ? 'Private event' : $key;
        }
    };
    registry::$raid = $fixture;
    if (str_starts_with($mode, 'signup-single')) {
        $page = new class extends calendarevent_pageobject {
            public $ntfy, $controller_path_plain = '/', $page_path = 'raid';
            public $result;
            public function __construct() {}
            public function display($mssg = false) { $this->result = $mssg; }
        };
        $page->in = $page->pdh = $page->config = $page->time = $page->user = $fixture;
        $page->ntfy = $fixture;
        $page->update_status();
    } else {
        $page = (new ReflectionClass(calendar_pageobject::class))->newInstanceWithoutConstructor();
        $page->in = $page->pdh = $page->config = $page->time = $page->user = $page->core = $fixture;
        $page->mass_signin();
    }
    $expected = in_array($mode, ['signup-single', 'signup-single-group', 'signup-single-failed', 'signup-bulk', 'signup-bulk-mixed', 'signup-bulk-failed'], true)
        ? [['calendar_raids_attendees', 'update_status', [42, 17, 2, 1, 0, 0, FixtureCalendar::NOTE]]] : [];
    if ($fixture->writes !== $expected) {
        throw new LogicException('Unexpected signup writes');
    }
    $recipients = match ($mode) {
        'signup-single' => [23, 29],
        'signup-single-group' => [19, 23, 29],
        default => [],
    };
    if ($fixture->notifications !== ($recipients ? [['calendarevent_char_statuschange', '42_17', $recipients]] : [])) {
        throw new LogicException('Signup must keep the existing unique leader, creator and admin recipients');
    }
    if ($mode === 'signup-single-failed' && $page->result !== false) {
        throw new LogicException('Rejected signup must render without a success or a new message');
    }
    if ($mode === 'signup-single' && ($page->result['style'] !== 'success' || $fixture->flushes !== 1)) {
        throw new LogicException('Signup with a literal percent in the title must refresh and render success');
    }
    if ($fixture->messages) {
        throw new LogicException('Bulk signup added a message to the inherited flow');
    }
    echo 'Signup policy preserved';
    exit;
}
if ($mode === 'raid-render') {
    abstract class gen_class { public $pdh, $pfh, $root_path, $server_path, $pm; }
    require '/workspace/core/game.class.php';
    require '/workspace/core/pageobjects/calendar_pageobject.class.php';
    require '/workspace/core/pageobjects/calendarevent_pageobject.class.php';
    require '/workspace/core/data_handler/includes/modules/read/roles/pdh_r_roles.class.php';
    require '/workspace/core/data_handler/includes/modules/read/user/pdh_r_user.class.php';
    require '/workspace/core/data_handler/includes/modules/read/calendar_events/pdh_r_calendar_events.class.php';
    require '/workspace/libraries/bbcode/bbcode.class.php';
    require '/workspace/core/html/hdropdown.class.php';

    $fixture = new class extends FixtureCalendar {
        public array $vars = [];
        public array $characters = [];
        public array $blocks = [];
        public int $id = 31;
        public bool $hasGuest = false;
        public bool $retiredRole = false;
        public bool $ordinaryAttendee = false;
        public bool $canSeeNotes = false;
        public ?string $attendeeNote = '';
        public ?string $eventNote = '';
        private pdh_r_calendar_events $events;
        public string $raidName = 'Fixture %s';
        private pdh_r_user $reader;
        private pdh_r_roles $roles;
        private game $roleGame;

        public function __construct() {
            $this->data['user_id'] = 31;
            $this->time = self::START - 7200;
            $this->reader = new pdh_r_user();
            $this->reader->pdh = $this;
            $this->events = new pdh_r_calendar_events();
            $this->events->bbcode = (new ReflectionClass(bbcode::class))->newInstanceWithoutConstructor();
            $this->roles = new pdh_r_roles();
            $this->roles->pdc = $this;
            $this->roles->init();
            $this->roleGame = (new ReflectionClass(game::class))->newInstanceWithoutConstructor();
            (new ReflectionProperty(game::class, 'game'))->setValue($this->roleGame, 'wow');
            $this->roleGame->pdh = $this->roleGame->pfh = $this;
            $this->roleGame->root_path = '/workspace/';
            $this->roleGame->server_path = '/';
        }

        public function get($key, $field = '', $args = []) {
            $extension = ['calendarmode' => 'raid', 'raidmode' => $this->retiredRole ? 'role' : 'none', 'distribution' => [1 => 0],
                'raid_eventid' => 12, 'raidleader' => 0, 'raid_value' => 0, 'deadlinedate' => 1, 'attendee_count' => 0];
            $this->events->events = [42 => ['notes' => $this->eventNote]];
            return match ($key) {
                'calendars' => $field === 'feed' ? '' : parent::get($key, $field, $args),
                'event' => $field === 'name' ? $this->raidName : parent::get($key, $field, $args),
                'calendar_events' => match ($field) {
                    'id_list' => [42],
                    'calendartype' => 1,
                    'private_userperm' => true,
                    'notes' => $this->events->get_notes(...$args),
                    'data' => ['timestamp_start' => self::START, 'timestamp_end' => self::END,
                        'extension' => $extension, 'closed' => 0, 'notes' => '', 'creator' => 31, 'calendar_id' => 5],
                    'extension' => $extension,
                    'next_raid', 'prev_raid', 'raidstatus', 'transformed_raid_link', 'raid_raidgroups', 'creatorid' => 0,
                    default => parent::get($key, $field, $args),
                },
                'member' => match ($field) {
                    'connection_id' => $this->characters ?: false,
                    'mainid' => $args === [17] ? 12 : false,
                    'name', 'memberlink' => 'Synthetic retired-role character',
                    'classid', 'level' => 1,
                    'userid' => $args === [17] ? 31 : false,
                    default => [],
                },
                'user' => match ($field) {
                    'mainchar' => $this->reader->get_mainchar($args[0]),
                    'name' => 'Synthetic member',
                    default => [],
                },
                'calendar_raids_attendees' => match ($field) {
                    'myattendees' => null,
                    'attendees', 'chars_with_wrong_role' => ($this->retiredRole || ($field === 'attendees' && $this->ordinaryAttendee)) ? [17 => [
                        'member_role' => $this->retiredRole ? 21 : 1, 'signup_status' => 1, 'timestamp_signup' => self::START,
                        'timestamp_change' => 0, 'note' => $this->attendeeNote, 'random_value' => 0, 'signedbyadmin' => 0,
                    ]] : null,
                    'status' => '4',
                    'html_status' => '',
                    default => [],
                },
                'calendar_raids_guests' => $field === 'count' ? 0 : ($this->hasGuest ? [['status' => 1, 'name' => 'Guest']] : []),
                'calendar_raid_guests' => $this->hasGuest ? 1 : 0,
                'calendar_raid_status' => [0, 1, 2, 3, 4],
                'calendar_raid_status_user' => [1, 2, 3],
                'pdh_roles_table.roles' => [1 => ['name' => 'Synthetic role', 'icon' => '2.png']],
                'pdh_roles_table.roles_id' => [1 => 'Synthetic role'],
                'roles' => $field === 'icon' ? $this->roles->get_icon($args[0]) : [],
                'calendar_raid_nsfilter' => [],
                'article_categories' => ['social_share_buttons' => false],
                default => parent::get($key, $field, $args),
            };
        }

        public function assign_vars($values): void { $this->vars = $values + $this->vars; }
        public function set_vars($values): void { $this->assign_vars($values); }
        public function build($page, $title = '', $id = 0): string { return parent::build($page, $title, $id); }
        public function lang($key): string { return is_array($key) ? 'Status '.$key[1] : $key; }
        public function build_dropdown_menu($title, $items, $class): array { return $items; }
        public function get_primary_classes($filter): array { return [1 => 'Synthetic class']; }
        public function assign_block_vars($block, $values): void { $this->blocks[$block][] = $values; }
        public function decode_entity($text): string { return $text; }
        public function user_date($stamp): string { return gmdate('H:i', $stamp); }
        public function get_groups_with_active_auth($right): array { return $right === 'u_calendar_raidnotes' ? [9] : []; }
        public function check_group($groups, $die): bool { return $this->canSeeNotes && $groups === [9]; }
        public function FolderPath($folder, $type): string { return '/workspace/tools/dev-environment/'; }
        public function decorate($type, $id, ...$args) {
            return $type === 'roles'
                ? (new ReflectionMethod(game::class, 'decorate_roles'))->invoke($this->roleGame, $id, ...$args)
                : '';
        }
        public function __call($method, $args) {
            return match ($method) {
                'aget', 'maget', 'sort' => [],
                'buildlink', 'get_name', 'simpleBuild' => '',
                'exists', 'isRegistered', 'get_game_settings', 'callFunc' => false,
                'json_dropdown', 'dd_ajax_request' => ['', ''],
                'add_js', 'add_rssfeed', 'callSocialPlugins', 'Collapse', 'Dialog', 'SetVars' => null,
                default => throw new LogicException('Unexpected raid fixture method '.$method),
            };
        }
    };

    registry::$raid = $fixture;
    $listing = (new ReflectionClass(calendar_pageobject::class))->newInstanceWithoutConstructor();
    $listing->config = $listing->in = $listing->pdh = $listing->routing = $listing->time = $listing->user = $fixture;
    foreach ([0, 1] as $count) {
        $fixture->hasGuest = $count === 1;
        $events = $listing->get_json_helper(5);
        if (count($events) !== 1 || $events[0]['editable'] ||
            !str_contains($events[0]['rstatusdata'], 'raid_status1">Status 1: '.$count.'</div>')) {
            throw new LogicException('Member raid listing must keep read-only status counts');
        }
    }
    $fixture->hasGuest = false;
    foreach ([[null, '', ''], ['[b]Fixture[/b] & text', '<strong>Fixture</strong> &amp; text', 'Fixture & text']] as [$raw, $html, $plain]) {
        $fixture->eventNote = $raw;
        if ($listing->get_json_helper(5)[0]['note'] !== $html || $fixture->get('calendar_events', 'notes', [42]) !== $plain) {
            throw new LogicException('Native calendar must preserve empty or formatted event notes');
        }
    }

    $raid = (new ReflectionClass(calendarevent_pageobject::class))->newInstanceWithoutConstructor();
    $raid->acl = $raid->bbcode = $raid->comments = $raid->config = $raid->core = $raid->env = $raid->game = $fixture;
    $raid->hooks = $raid->in = $raid->jquery = $raid->pdh = $raid->routing = $raid->social = $raid->time = $raid->tpl = $raid->user = $fixture;
    $raid->display();
    $vars = $fixture->vars;
    if (!$vars['NO_CHAR_ASSIGNED'] || $vars['IS_SIGNEDIN'] || $vars['SUBSCRIBED_MEMBER_ID'] !== null ||
        $vars['PLAYER_NOTE'] !== null || $vars['MENU_OPTIONS'][1]['perm'] || !$vars['MENU_OPTIONS'][5]['perm'] ||
        !str_contains($vars['DD_RAIDGROUPS'], 'onchange=') || $vars['template_file'] !== 'calendar/viewcalraid.html' ||
        $fixture->get('user', 'mainchar', [31]) !== false ||
        $vars['page_title'] !== 'Fixture raidevent_raid_show_title, 10:30 10:30') {
        throw new LogicException('Raid display must preserve no-character/no-signup output and member controls');
    }
    $fixture->characters = [17];
    if ($fixture->get('user', 'mainchar', [31]) !== 12) {
        throw new LogicException('Main character lookup must preserve the linked character result');
    }
    $fixture->retiredRole = true;
    $fixture->blocks = [];
    $fixture->vars = [];
    $fixture->raidName = 'Fixture raid 100%';
    $raid->display();
    $retiredCategories = array_values(array_filter($fixture->blocks['raidstatus.classes'],
        static fn($category) => $category['ID'] === -9 && $category['SHOW'] && $category['COUNT'] === 1));
    $attendees = $fixture->blocks['raidstatus.classes.status'];
    if (count($retiredCategories) !== 1 || count($attendees) !== 1 ||
        $retiredCategories[0]['CLASS_ICON'] !== false ||
        $attendees[0]['NAME'] !== 'Synthetic retired-role character' || $attendees[0]['GUEST'] ||
        $fixture->vars['page_title'] !== 'Fixture raid 100%, 10:30 10:30' ||
        !str_contains($fixture->decorate('roles', 1), "src='/games/wow/icons/roles/2.png'")) {
        throw new LogicException('Raid display must preserve valid role icons and show retired-role characters without an icon or guest');
    }
    $fixture->retiredRole = false;
    $fixture->ordinaryAttendee = true;
    $note = 'Fixture "note" & detail';
    foreach ([[null, true], [$note, false], [$note, true]] as [$raw, $visible]) {
        $fixture->attendeeNote = $raw;
        $fixture->canSeeNotes = $visible;
        $fixture->blocks = [];
        $raid->display();
        $rows = $fixture->blocks['raidstatus.classes.status'];
        $publicNote = $visible && $raw !== null ? $raw : false;
        $tooltip = $publicNote ? htmlspecialchars('<i class="fa fa-comment"></i> Fixture \'note\' & detail') : false;
        if (count($rows) !== 1 || $rows[0]['NOTE'] !== ($raw ?? false) ||
            $rows[0]['NOTE_PUBLIC'] !== $publicNote || $rows[0]['NOTE_TT'] !== $tooltip) {
            throw new LogicException('Ordinary raid roster must preserve note text and its visibility or render no note for NULL');
        }
    }
    echo 'Native raid rendering preserved status counts, member controls, character lookup and role icons';
    exit;
}
if ($mode === 'offline-tooltip') {
    if (function_exists('curl_exec') || ini_get('allow_url_fopen')) {
        throw new LogicException('Tooltip fixture needs disabled outbound transports');
    }

    define('EQDKP_PROJECT_URL', 'https://fixture.invalid/');
    define('GAME_IMPORTER_CLIENTID', 'synthetic');
    define('GAME_IMPORTER_CLIENTSECRET', 'synthetic');
    abstract class gen_class { public $pdl; }
    abstract class game_generic extends gen_class { public $game, $config, $pdh; }
    require '/workspace/core/urlfetcher.class.php';
    require '/workspace/games/wow/objects/bnet_armory.class.php';
    require '/workspace/games/wow/wow.class.php';

    $transport = (new ReflectionClass(urlfetcher::class))->newInstanceWithoutConstructor();
    $transport->pdl = new class {
        public function type_known($name): bool { return true; }
        public function log(...$args): void {}
    };
    (new ReflectionMethod(urlfetcher::class, '__construct'))->invoke($transport);

    $armory = new class($transport) extends bnet_armory {
        public array $cacheWrites = [];
        public function __construct(private urlfetcher $transport) { parent::__construct(); }
        public function __get($name) { return $name === 'puf' ? $this->transport : null; }
        protected function get_CachedData($filename, $force = false, $binary = false, $returniffalse = false, $returnServerPath = false) {
            return false;
        }
        protected function set_CachedData($json, $filename, $binary = false) {
            $this->cacheWrites[] = match (true) {
                str_starts_with($filename, 'client_token_id_') && $json === false => 'empty token',
                str_starts_with($filename, 'client_token_ts_') && is_int($json) => 'expiry',
                str_starts_with($filename, 'client_token_') && $json === false => 'empty response',
                default => throw new LogicException('Offline Armory changed its cache output'),
            };
        }
    };
    $game = (new ReflectionClass(wow::class))->newInstanceWithoutConstructor();
    $game->game = new class($armory) {
        public array $obj;
        public function __construct($armory) { $this->obj = ['armory' => $armory]; }
        public function new_object(...$args): void {}
        public function glang($key): string { return $key; }
    };
    $game->config = new FixtureCalendar();
    $game->pdh = new class {
        public function get($module, $field, $args) {
            return $field === 'array' ? ['name' => 'Synthetic member'] : 'Fixture realm';
        }
        public function geth($module, $field, $args) { return 'local talent'; }
    };
    $expected = ['talents_tt_1: local talent', 'talents_tt_2: local talent', 'caltooltip_itemlvl: --'];
    if ($game->calendar_membertooltip(17) !== $expected || $game->calendar_membertooltip(18) !== $expected ||
        $transport->fetch('https://fixture.invalid/') !== false ||
        $transport->get_method() !== '') {
        throw new LogicException('An offline tooltip must preserve local data and omit unavailable item level');
    }
    if (array_slice($armory->cacheWrites, 0, 3) !== ['empty response', 'empty token', 'expiry']) {
        throw new LogicException('Offline Armory changed its original cache attempt order: '.implode(', ', $armory->cacheWrites));
    }
    echo "Offline raid tooltip used local data";
    exit;
}
if (str_starts_with($mode, 'incoming') || $mode === 'native') {
    if ($mode !== 'native') {
        stream_wrapper_unregister('http');
        stream_wrapper_register('http', FixtureCalendarStream::class);
    }
    require '/workspace/core/pageobjects/calendar_pageobject.class.php';
    $page = (new ReflectionClass(calendar_pageobject::class))->newInstanceWithoutConstructor();
    (new ReflectionMethod(pageobject::class, '__construct'))->invoke($page);
    $events = $page->get_json_helper($mode === 'native' ? 7 : 5);
    echo json_encode(['version' => defined('ICALCREATOR_VERSION') ? ICALCREATOR_VERSION : null, 'events' => $events], JSON_THROW_ON_ERROR);
    exit;
}

$pageClass = str_starts_with($mode, 'attendance-') ? 'calendareventexport_pageobject' : 'calendarevent_pageobject';
require '/workspace/core/pageobjects/'.$pageClass.'.class.php';
$page = (new ReflectionClass($pageClass))->newInstanceWithoutConstructor();
if (str_starts_with($mode, 'attendance-')) {
    require '/workspace/core/html/hdropdown.class.php';
    $fixture = new class extends FixtureCalendar {
        public array $vars = [];
        private bool $calendarReadable = false;

        public function check_pageobject($page, $die = true, $viewer = 0): bool {
            if ($page !== 'calendar' || !$die) {
                throw new LogicException('Attendance must enforce Calendar read permission');
            }
            if ($GLOBALS['mode'] === 'attendance-calendar-denied') {
                message_die('Permission denied');
            }
            return $this->calendarReadable = true;
        }

        public function get($key, $field = '', $args = []) {
            if (!$this->calendarReadable || ($GLOBALS['mode'] === 'attendance-denied' &&
                !in_array([$key, $field], [['eventid', 0], ['calendar_events', 'data'], ['calendar_events', 'private_userperm']], true))) {
                throw new LogicException('Attendance read data or reached dispatch past a denied guard');
            }
            return match ($key) {
                'output' => '',
                'raid_groups' => [1],
                default => parent::get($key, $field, $args),
            };
        }
        public function lang($key): string { return $key === 'calendar_page_private' ? parent::lang($key) : $key; }
        public function get_game(): string { return 'dummy'; }
        public function aget($module, $field, $default, $args): array { return [1 => 'Synthetic group']; }
        public function assign_var($key, $value): void { $this->vars[$key] = $value; }
        public function assign_vars($values): void { $this->vars += $values; }
        public function set_vars($values): void { $this->assign_vars($values); }
        public function add_js($script, $where): void {}
    };
    $page->core = $page->game = $page->tpl = $page->user = $fixture;
    $page->__construct();
    $vars = $fixture->vars;
    if ($vars['template_file'] !== 'calendar/raidevent_export.html' ||
        $vars['EXPORT_OUTPUT'] !== 'raidevent_raid_export_indx' ||
        !str_contains($vars['DROPDOWN'], 'id="exportdropdown"')) {
        throw new LogicException('Attendance dialog must render its module selector before an export is chosen');
    }
    foreach (['CSVexport' => 'CSV', 'CSVpointexport' => 'CSV & DKP', 'NSVexport' => 'NSV'] as $module => $label) {
        if (!preg_match('/<option value="'.preg_quote($module, '/').'"[^>]*>'.preg_quote($label, '/').'<\/option>/', $vars['DROPDOWN'])) {
            throw new LogicException('Attendance dialog lost a registered module: '.$module);
        }
    }
    echo 'Attendance dialog renders the shipped module choices without dispatch';
} else {
    (new ReflectionMethod(pageobject::class, '__construct'))->invoke($page);
    $page->generate_ical();
}
