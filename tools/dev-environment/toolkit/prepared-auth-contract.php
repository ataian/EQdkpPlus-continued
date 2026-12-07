<?php

// An isolated product-authentication fixture. Its account and sign-in state are synthetic.
define('EQDKP_INC', true);
define('ANONYMOUS', -1);
#[AllowDynamicProperties]
class gen_class {
    public array $unused = [];
    public function __destruct() {}
}
class registry {
    public static function get_const($name) { return '/workspace/'; }
    public static function add_const($name, $value) {}
}
function clean_username($name) { return strtolower($name); }
function generateRandomBytes($length = 32) { return random_bytes($length); }
function random_string($length) { return substr(bin2hex(random_bytes($length)), 0, $length); }
function set_cookie($name, $value, $expiry) { $GLOBALS['fixtureCookies'][$name] = $value; }

require '/workspace/core/password.class.php';
require '/workspace/core/auth/auth_db.class.php';

function check($condition, $diagnosis) {
    if (!$condition) {
        throw new RuntimeException($diagnosis);
    }
}

class FixtureDatabase {
    public array $sessions = [];
    public function __construct(public array $account) {}

    public function prepare($sql) {
        return new class($this, $sql) {
            public int $numRows = 1;
            private array $values = [];
            public function __construct(private FixtureDatabase $db, private string $sql) {}
            public function set($values) { $this->values = $values; return $this; }
            public function execute(...$args) {
                if (str_starts_with($this->sql, 'SELECT')) {
                    $this->numRows = in_array($args[0], [$this->db->account['user_id'], 'fixture-user'], true) ? 1 : 0;
                } elseif (str_starts_with($this->sql, 'INSERT INTO __sessions')) {
                    $this->db->sessions[$this->values['session_id']] = $this->values;
                } elseif (str_starts_with($this->sql, 'DELETE FROM __sessions')) {
                    unset($this->db->sessions[$args[0]]);
                } elseif (str_starts_with($this->sql, 'UPDATE __users')) {
                    $this->db->account = array_replace($this->db->account, $this->values);
                } else {
                    throw new RuntimeException('Unexpected fixture query');
                }
                return $this;
            }
            public function fetchAssoc() { return $this->db->account; }
        };
    }
}

class FixtureAuth extends auth_db {
    public function __construct(FixtureDatabase $db, public password $pw) {
        $this->db = $db;
        $this->config = new class { public function get($name) { return false; } };
        $this->in = new class { public function get($name) { return ''; } };
        $this->pdl = new class {
            public function type_known($name) { return true; }
            public function log(...$args) {}
        };
        $this->env = new class {
            public string $ip = '127.0.0.1';
            public string $useragent = 'isolated-fixture';
            public string $current_page = '';
            public function is_bot($agent) { return false; }
        };
        $this->time = (object) ['time' => time()];
        $this->data = ['session_current' => $this->time->time, 'user_id' => ANONYMOUS];
    }
}

$pw = new password();
$secret = 'synthetic ordinary password';
if ($argv[1] === 'seed') {
    $db = new FixtureDatabase(['user_id' => 42, 'user_active' => 1, 'user_email_confirmed' => 1,
                               'user_password' => $pw->hash($secret), 'user_login_key' => '']);
    $auth = new FixtureAuth($db, $pw);
    check($auth->login('fixture-user', $secret, true), 'Fixture initial Remember Me sign-in failed');
    $cookie = ['data' => json_decode(base64_decode($GLOBALS['fixtureCookies']['data']), true, 512, JSON_THROW_ON_ERROR)];
    check($auth->autologin($cookie) !== false, 'Fixture initial Remember Me was unavailable');
    file_put_contents($argv[2], json_encode([$db->account, $cookie], JSON_THROW_ON_ERROR));
    exit;
}
if ($argv[1] === 'resume') {
    [$account, $cookie] = json_decode(file_get_contents($argv[2]), true, 512, JSON_THROW_ON_ERROR);
    $auth = new FixtureAuth(new FixtureDatabase($account), $pw);
    check($auth->autologin($cookie) !== false, 'Opted-in Remember Me failed across fixture restart');
    echo "New Remember Me state survived a separate synthetic process\n";
    exit;
}

[$account, $retired] = json_decode(file_get_contents($argv[2]), true, 512, JSON_THROW_ON_ERROR);
$db = new FixtureDatabase($account);
$auth = new FixtureAuth($db, $pw);
check($auth->autologin($retired) === false, 'Retired fixture remember state was accepted');
check($auth->login('fixture-user', $secret, false), 'Ordinary fixture password failed');
$ordinary = json_decode(base64_decode($GLOBALS['fixtureCookies']['data']), true, 512, JSON_THROW_ON_ERROR);
check(!isset($ordinary['auto_login_id']) && $db->account['user_login_key'] === '',
      'Ordinary fixture sign-in persisted a key without opt-in');
check($auth->login('fixture-user', $secret, true), 'Fixture Remember Me sign-in failed');
$persistent = ['data' => json_decode(base64_decode($GLOBALS['fixtureCookies']['data']), true, 512, JSON_THROW_ON_ERROR)];
check(!empty($db->account['user_login_key']) && $auth->autologin($persistent) !== false,
      'New fixture remember state was not accepted');
file_put_contents($argv[2], json_encode([$db->account, $persistent], JSON_THROW_ON_ERROR));
echo "Retired synthetic remember state was rejected. Ordinary password and opt-in Remember Me passed.\n";
