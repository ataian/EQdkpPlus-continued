<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('EQDKP_INC', true);
class registry {
    public static function fetch($name, $params = []) {
        return match ($name) {
            'env' => (object) ['httpHost' => 'https://fixture.invalid'],
            'myemojione' => new class { public function shortcodeToImage($text) { return $text; } },
            default => throw new LogicException('Unexpected fixture service'),
        };
    }
}
abstract class pdh_r_generic {}
abstract class gen_class {
    public function __get($name) {
        return $name === 'time' ? new class {
            public function DateRSS($timestamp): string { return gmdate(DATE_RSS, $timestamp); }
        } : null;
    }
}
require '/workspace/core/core.functions.php';
require '/workspace/core/input.class.php';
require '/workspace/core/feed.class.php';
require '/workspace/core/data_handler/includes/modules/read/articles/pdh_r_articles.class.php';
require '/workspace/core/data_handler/includes/modules/read/article_categories/pdh_r_article_categories.class.php';

function hasTags(pdh_r_articles $articles): bool {
    $tags = $articles->get_tags(1);
    return count($tags) && $tags[0] != '';
}

$fixture = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
$articles = new pdh_r_articles();
$articles->articles = [1 => ['tags' => '']];
try {
    hasTags($articles);
    throw new LogicException('Empty string did not reproduce the article count failure');
} catch (TypeError) {
    // The old fixture returned a string to the renderer.
}

$articles->articles = [1 => $fixture['article']];
$categories = new pdh_r_article_categories();
$categories->categories = [1 => $fixture['category']];
if (hasTags($articles) || $articles->get_tags(1) !== [] || $articles->get_votes_users(1) !== []
    || $articles->get_page_objects(1) !== [] || $categories->get_aggregation(1) !== []) {
    throw new LogicException('Fixture metadata did not decode as empty lists');
}
echo "Product readers returned empty lists for the synthetic article and category\n";

require '/workspace/core/constants.php';
abstract class pdh_w_generic {
    public $root_path = '/workspace/';
    public $user, $pdh, $db, $bbcode, $time, $logs, $hooks;
}
require '/workspace/core/data_handler/includes/modules/write/articles/pdh_w_articles.class.php';

$writer = new class extends pdh_w_articles {
    public function __construct() {}
};
$writer->pdh = new class($fixture['article']) {
    public array $hooks = [];
    public function __construct(private array $article) {}
    public function get($module, $field, $arguments) {
        return $field === 'alias' ? $this->article['alias'] : $this->article + array_fill_keys(
            ['featured', 'comments', 'votes', 'show_from', 'show_to', 'user_id', 'date', 'hide_header'], 0);
    }
    public function enqueue_hook($hook) { $this->hooks[] = $hook; }
};
$writer->db = new class {
    public array $stored;
    public function prepare($sql) {
        if ($sql !== 'UPDATE __articles :p WHERE id=?') throw new LogicException('Unexpected article query');
        return $this;
    }
    public function set($data) { $this->stored = $data; return $this; }
    public function execute($id) { return $id === 1; }
};
$writer->user = new class {
    public int $id = 2;
    public function check_auth($permission, $fail) {
        if ($permission !== 'u_articles_script') throw new LogicException('Unexpected script permission');
        return false;
    }
};
$writer->bbcode = new class { public function replace_shorttags($text) { return $text; } };
$writer->time = (object) ['time' => 1];
$writer->logs = new class { public function diff(...$arguments) { return []; } };
$writer->hooks = new class { public function isRegistered($hook) { return false; } };
$savedTitle = serialize(['english' => 'Guild’s A & B']);
$html = '<p title="Cr&#233;m&#xE9;">Málaga &amp; Zürich — édition synthétique.</p>';
$expectedHtml = '<p title="Crémé">Málaga & Zürich — édition synthétique.</p>';
$diagnostics = [];
set_error_handler(static function (int $severity) use (&$diagnostics): bool {
    $diagnostics[] = $severity;
    return true;
});
try {
    $saved = $writer->update(1, $savedTitle, $html, [], '', $fixture['article']['alias'],
        1, 0, (int) $fixture['article']['category'], 2, 0, 0, 1, '', '', 0);
} finally {
    restore_error_handler();
}
if ($saved !== 1 || $diagnostics || $writer->db->stored['title'] !== $savedTitle ||
    $writer->db->stored['text'] !== htmlspecialchars($expectedHtml) ||
    $writer->pdh->hooks !== ['articles_update', 'article_categories_update']) {
    throw new LogicException('Ordinary editor update changed its stored Unicode or emitted PHP diagnostics');
}
echo "Article update preserved Unicode title and filtered markup without script permission\n";

$previewErrorHandler = static function (int $severity, string $message, string $file, int $line): never {
    throw new ErrorException($message, 0, $severity, $file, $line);
};
set_error_handler($previewErrorHandler);

if (unserialize_noclasses(null) !== false ||
    unserialize_noclasses(serialize(['title' => 'Guild’s A & B'])) !== ['title' => 'Guild’s A & B']) {
    throw new LogicException('Optional serialized article data changed');
}

$firstImage = get_first_image('<p>Málaga & Zürich</p><img src="https://fixture.invalid/art.png?a=1&amp;b=2">');
if ($firstImage !== 'https://fixture.invalid/art.png?a=1&b=2') {
    throw new LogicException('Article preview changed the image URL');
}
echo "Article preview preserved the image URL with a literal ampersand in the body\n";

$wrapper = '<preview-card><!-- <img src="/ignored.png"> --><img src="">'
    . '<img src="/images/global/default-item.png?size=120&lang=en"></preview-card><img src="/second.png">';
$firstImage = get_first_image($wrapper);
$emptyImage = get_first_image('<preview-card></preview-card>');
if ($firstImage !== 'https://fixture.invalid/images/global/default-item.png?size=120&lang=en' ||
    $emptyImage !== '' ||
    get_first_image('<img src="/eqdkp/news/thumb/Málaga.png?a=1&b=2">', true) !==
        'https://fixture.invalid/eqdkp/news/Málaga.png?a=1&b=2') {
    throw new LogicException('Article preview changed first-image selection or empty fallback');
}
foreach (['<p>Text</unmatched-preview>', '<img src=>', '<p>Text &lang=en</p>', '<img src="/image.png?x=&#65=">'] as $malformed) {
    try {
        get_first_image($malformed);
        throw new LogicException('Article preview did not report unrelated malformed markup');
    } catch (ErrorException $error) {
        if (!in_array($error->getSeverity(), [E_WARNING, E_USER_WARNING], true)) {
            throw $error;
        }
    }
}
if (set_error_handler($previewErrorHandler) !== $previewErrorHandler) {
    throw new LogicException('Article preview did not restore the caller error handler');
}
restore_error_handler();
echo "HTML5 article preview selected the first image without wrapper warnings and reported malformed markup\n";

require '/workspace/core/socialplugins.class.php';
$categories->categories[1]['description'] = htmlspecialchars($wrapper);
set_error_handler($previewErrorHandler);
try {
    foreach ([[true, false], [true, true], [false, false]] as [$enabled, $useLogo]) {
        $social = new class extends socialplugins {
            public $config, $user, $pfh, $tpl, $env;
            public $root_path = '/workspace/';
        };
        $social->config = new class($enabled) {
            public function __construct(private bool $enabled) {}
            public function get($key) { return $key === 'sp_opengraph_tags' ? $this->enabled : ''; }
        };
        $social->user = new class {
            public $style = ['template_path' => 'eqdkp_bfa'];
            public function removeSIDfromString($request) { return $request; }
        };
        $social->pfh = new class {
            public function FolderPath(...$args) { return '/workspace/templates/eqdkp_bfa/images/'; }
        };
        $social->tpl = new class {
            public string $metadata = '';
            public function add_meta($tag) { $this->metadata .= $tag; }
        };
        $social->env = (object) [
            'link' => 'https://fixture.invalid/',
            'httpHost' => 'https://fixture.invalid',
            'request' => '/index.php?c=1',
        ];
        $categoryImage = $social->getFirstImage(xhtml_entity_decode($categories->get_description(1)));
        if ($categoryImage !== $firstImage) {
            throw new LogicException('Category description selected a different image');
        }
        $social->callSocialPlugins('Category preview', '', $useLogo ? $emptyImage : $categoryImage);
        preg_match('/<meta property="og:image" content="([^"]*)"\s*\/>/', $social->tpl->metadata, $match);
        $expectedImage = $useLogo
            ? 'https://fixture.invalid/templates/eqdkp_bfa/images/logo.svg'
            : $categoryImage;
        if (($match[1] ?? null) !== ($enabled ? $expectedImage : null)) {
            throw new LogicException('Open Graph preview, logo fallback or disabled state changed');
        }
    }
} finally {
    restore_error_handler();
}
echo "Category description, Open Graph preview, logo fallback and disabled metadata passed\n";

$input = new input();
$input->_caching = false;
$legacy = filter_id('string');
$title = 'Guild’s A & B';
$values = [
    $title,
    "<b>Málaga</b> & \"O'Neil\"",
    "Existing &amp; &#39; entities",
    "Tags <em title=\"a > b\">with attributes</em>",
    "A < B > C and a NUL\0 byte",
    "HTML comment <!-- text --> and <?pi test ?>",
    'Falls back on <img>',
    '<b></b>',
    '',
    '0',
];

foreach ($values as $index => $text) {
    $expected = filter_var($text, $legacy);
    $input->inject('synthetic', $text);
    if (sanitize($text) !== $expected ||
        $input->get('synthetic', 'fallback') !== ($expected === '' ? 'fallback' : $expected)) {
        throw new LogicException("Default text filtering diverged at synthetic value $index");
    }
    $expected = filter_var($text, $legacy, FILTER_FLAG_NO_ENCODE_QUOTES);
    if ($input->get('synthetic', 'fallback', 'noencquotes') !== ($expected === '' ? 'fallback' : $expected)) {
        throw new LogicException("The noencquotes input representation changed at synthetic value $index");
    }
}

$nested = ['text' => $values, 'other' => ['empty' => '', 'number' => 42, 'zero' => false, 'null' => null]];
$_POST['synthetic'] = $nested;
if (sanitize($nested) !== filter_var_array($nested, $legacy) ||
    $input->getArray('synthetic') !== filter_var_array($nested, $legacy) ||
    $input->get('synthetic:text:0') !== $title) {
    throw new LogicException('Nested input changed its values or shape');
}

$articles->articles[1]['title'] = $input->get('synthetic:text:0');
if ($articles->get_title(1, true) !== $title) {
    throw new LogicException('The article reader changed the synthetic stored title');
}
$feed = new feed();
$feed->title = $title;
$feed->description = 'Synthetic article feed';
$feed->link = $feed->feedfile = 'https://fixture.invalid/feed';
$description = 'Synthetic note with brackets ]]> and an ampersand &';
$feed->addItem(new feeditems([
    'title' => sanitize($articles->get_title(1, true)),
    'description' => $description,
    'link' => 'https://fixture.invalid/article?a=1&b=2',
    'published' => 0,
    'customitems' => [],
]));
$rss = simplexml_load_string($feed->show());
if ((string)$rss->channel->item->description !== $description ||
    (string)$rss->channel->item->title !== $title ||
    (string)$rss->channel->item->link !== 'https://fixture.invalid/article?a=1&b=2') {
    throw new LogicException('Article RSS values changed after XML decoding');
}

restore_error_handler();
echo "Legacy shared text representations and synthetic article title passed\n";

require '/workspace/core/data_handler/includes/modules/read/user/pdh_r_user.class.php';
$identityReader = new pdh_r_user();
$identityReader->users = [2 => [
    'username_clean' => 'málaga editor',
    'user_email_clean' => 'editor@fixture.invalid',
]];
// This synthetic fixture starts at the same boundary as the decrypted user cache.
(new ReflectionProperty(pdh_r_user::class, 'blnDecryptedAll'))->setValue($identityReader, true);
foreach ([
    ['username', 'Málaga Reviewer', 'true'],
    ['username', 'MÁLAGA EDITOR', 'false'],
    ['user_email', 'reviewer+changed@fixture.invalid', 'true'],
    ['user_email', 'EDITOR@fixture.invalid', 'false'],
] as [$field, $typed, $expected]) {
    $input->inject($field, $typed);
    $lookup = $field === 'username' ? 'get_check_username' : 'get_check_email';
    $previous = $identityReader->$lookup(filter_var($typed, $legacy));
    $current = $identityReader->$lookup($input->get($field));
    if ($previous !== $expected || $current !== $expected) {
        throw new LogicException('Settings identity availability diverged for '.$field);
    }
}
echo "Settings changed username and email availability matched before/after filtering: available true, duplicate false\n";

require '/workspace/core/comments.class.php';
require '/workspace/core/notifications.class.php';
$comments = new class extends comments {
    public $pdh, $user, $bbcode, $routing, $time, $in, $hooks, $ntfy, $config;
    public $server_path = '/', $SID = '';
    public function __construct() {}
};
$viewer = new class {
    public int $id = 2;
    public array $data = [];
    public bool $profileAccess = true;
    public function is_signedin(): bool { return true; }
    public function check_auth($right, $die): bool { return $right === 'u_userlist' && $this->profileAccess; }
    public function check_group($group, $die): bool { return false; }
    public function lang($key): string { return $key; }
};
$comments->user = $viewer;
$comments->pdh = new class($viewer) {
    public bool $published = true;
    public bool $eventVisible = true;
    public bool $mixedAttachment = false;
    public int $discussionReads = 0, $authorReads = 0;
    public array $writes = [];
    public $wallReader;
    public function __construct(private object $viewer) {}
    public function get($module, $field, $arguments) {
        return match ([$module, $field]) {
            ['articles', 'data'] => in_array((string)$arguments[0], ['1', '2', '3'], true)
                ? ['category' => 1, 'published' => $this->published, 'show_from' => '', 'show_to' => '', 'comments' => (int)$arguments[0] !== 3]
                : false,
            ['articles', 'page_objects'] => match ((int)$arguments[0]) {
                2 => $this->mixedAttachment ? ['calendarevent', 'character'] : ['calendarevent'],
                3 => ['character'],
                default => [],
            },
            ['article_categories', 'user_permissions'] => ['read' => in_array($arguments[1], [2, 4, 5], true), 'update' => false, 'change_state' => false],
            ['article_categories', 'published'] => true,
            ['calendar_events', 'data'] => $arguments === [42] ? ['id' => 42, 'private' => 1] : false,
            ['calendar_events', 'private_userperm'] => $arguments[0] === 42 && in_array($arguments[1], [2, 4], true) && $this->eventVisible,
            ['articles', 'check_pageobject_permission'] => $arguments[0] === 'calendarevent',
            ['member', 'name'] => $arguments === [17] ? 'Synthetic character' : '',
            ['comment', 'filtered_list'] => $this->discussion($arguments[0], $arguments[1]),
            ['comment', 'data'] => $arguments === [55] ? ['page' => 'articles', 'attach_id' => '2_42'] : [
                'page' => end($this->writes)[2][3], 'attach_id' => end($this->writes)[2][0],
            ],
            ['user', 'data'] => $arguments === [2] ? ['id' => 2] : false,
            ['user', 'check_privacy'] => $this->wallReader->get_check_privacy(...$arguments),
            ['user', 'avatar_withtooltip'] => 'Synthetic avatar',
            ['user', 'name'] => 'Synthetic discussion author',
            default => throw new LogicException('Unexpected discussion data read'),
        };
    }
    private function discussion($page, $key): array {
        if ($page === 'articles' && ($this->viewer->id !== 2 || !$this->published)) {
            throw new LogicException('Unreadable parent reached the discussion data seam');
        }
        ++$this->discussionReads;
        $text = $page === 'userwall' ? 'Synthetic wall note' : match ($key) {
            2 => 'Synthetic discussion note',
            '2_42' => 'Synthetic attached event note',
            '2_17' => 'Synthetic mixed character note',
            '3_17' => 'Synthetic character note',
            default => throw new LogicException('Thread key did not reach the discussion reader intact'),
        };
        return [['userid' => 4, 'id' => 33, 'username' => 'Synthetic author', 'date' => 1, 'text' => $text, 'replies' => []]];
    }
    public function geth($module, $field, $arguments): string {
        ++$this->authorReads;
        return 'Synthetic discussion author';
    }
    public function put($module, $field, $arguments): int {
        $this->writes[] = [$module, $field, $arguments];
        return 34;
    }
    public function process_hook_queue(): void {}
};
$comments->bbcode = new class {
    public function SetSmiliePath($path): void {}
    public function toHTML($text) { return $text; }
    public function parse_shorttags($text, $tags) { return $text; }
    public function MyEmoticons($text) { return $text; }
};
$comments->routing = new class {
    public function build($page, $name, $id): string { return '/'.$page.'/'.$id; }
};
$comments->time = new class {
    public int $time = 1;
    public function createTimeTag($time, $label): string { return $label; }
    public function user_date($time, $format): string { return 'Synthetic date'; }
};
$visible = $comments->Content(2, 'articles');
if (!str_contains($visible, 'Synthetic discussion note') || !str_contains($visible, 'Synthetic discussion author')) {
    throw new LogicException('Readable parent lost its discussion or author');
}
$attached = $comments->Content('2_42', 'articles');
if (!str_contains($attached, 'Synthetic attached event note') || !str_contains($attached, 'Synthetic discussion author')) {
    throw new LogicException('Readable attached event lost its distinct discussion or author');
}
$comments->pdh->eventVisible = false;
if ($comments->Content('2_42', 'articles') !== '') throw new LogicException('Denied event returned discussion HTML');
$comments->pdh->eventVisible = true;
$viewer->id = 3;
if ($comments->Content(2, 'articles') !== '') throw new LogicException('Denied parent returned discussion HTML');
$viewer->id = 2;
$comments->pdh->published = false;
if ($comments->Content(2, 'articles') !== '' || $comments->pdh->discussionReads !== 2 || $comments->pdh->authorReads !== 2) {
    throw new LogicException('Unreadable parent exposed discussion or author data');
}
echo "Article discussion preserved permitted content and author fields behind parent read rights\n";

$comments->pdh->published = true;
$comments->pdh->mixedAttachment = true;
if (!str_contains($comments->Content('2_17', 'articles'), 'Synthetic mixed character note') ||
    !str_contains($comments->Content('2_42', 'articles'), 'Synthetic attached event note')) {
    throw new LogicException('A readable mixed parent lost a legacy attachment thread');
}
$comments->pdh->mixedAttachment = false;
$comments->UserID = 2;
$comments->config = new class {
    public function get($key) { return $key === 'enable_comments' ? 1 : []; }
};
$comments->in = new class {
    public $thread = '2_42';
    public string $page = 'articles';
    public function get($key, $default = '', $filter = '') {
        return match ($key) {
            'attach_id' => $this->thread, 'page' => $this->page, 'comment' => 'Ordinary fixture post',
            'ntfy_type' => $this->page === 'articles' ? 'comment_new_article' : '', 'ntfy_category' => 1, default => $default,
        };
    }
};
$comments->hooks = new class {
    public int $calls = 0;
    public function process($hook, $data, $return) { ++$this->calls; return $data; }
};
$comments->ntfy = new class extends notifications {
    public $pdh, $user, $comments, $routing, $time;
    public function __construct() {}
};
$comments->ntfy->user = $viewer;
$comments->ntfy->comments = $comments;
$comments->ntfy->pdh = new class($comments->pdh) {
    public array $calls = [];
    public function __construct(private object $policy) {}
    public function get($module, $field, $arguments) {
        if (in_array($module, ['comment', 'articles', 'calendar_events'], true)) return $this->policy->get($module, $field, $arguments);
        if ($module === 'notifications' && in_array($arguments[0], [60, 61], true)) {
            return match ($field) {
                'data' => ['user_id' => 4, 'type' => $arguments[0] === 60 ? 'comment_new_article' : 'calendarevent_new',
                    'dataset_id' => $arguments[0] === 60 ? 55 : 42],
                'type' => $arguments[0] === 60 ? 'comment_new_article' : 'calendarevent_new',
                'username' => 'Fixture notice author', 'additional_data' => 'Fixture event title',
                'time' => 1, 'link' => '/fixture-event', 'read' => 0,
            };
        }
        return match ([$module, $field, $arguments]) {
            ['user', 'notification_articlecategory_abos', [1, 34]] => [4],
            ['user', 'notification_articlecategory_abos', [1, 55]] => [4, 5],
            ['user', 'notification_settings', [4]], ['user', 'notification_settings', [2]] => [],
            ['user', 'notification_abo', ['comment_new_userwall', 2]],
            ['user', 'notification_abo', ['calendarevent_new', 4]], ['user', 'notification_abo', ['calendarevent_new', 5]] => true,
            ['notifications', 'all_notifications_for_user', [4]], ['notifications', 'notifications_for_user', [4]] => [60, 61],
            ['notification_types', 'data', ['comment_new_article']], ['notification_types', 'data', ['calendarevent_new']] => [
                'prio' => 0, 'category' => 'calendar', 'name' => '{PRIMARY} {ADDITIONAL}', 'icon' => '', 'group' => 0, 'group_at' => 0,
            ],
            default => throw new LogicException('Article notification tried to resolve an unconfigured delivery method'),
        };
    }
    public function put($module, $action, $arguments): int {
        $this->calls[] = [$module, $action, $arguments[0], $arguments[1]];
        return 35;
    }
    public function process_hook_queue(): void {}
};
set_error_handler(static function ($level, $message, $file, $line) {
    throw new ErrorException($message, 0, $level, $file, $line);
});
foreach ([2, '2_42', '3_17'] as $thread) {
    $comments->in->thread = $thread;
    ob_start();
    $comments->Save();
    if (!str_contains(ob_get_clean(), 'Synthetic discussion author')) throw new LogicException('Authorized post lost its refresh');
}
$viewer->id = 3;
$comments->UserID = 3;
$comments->in->thread = 2;
$comments->Save();
$viewer->id = 2;
$comments->UserID = 2;
$comments->in->thread = '2_42';
$comments->pdh->eventVisible = false;
$comments->Save();
restore_error_handler();
if ($comments->pdh->writes !== [
    ['comment', 'insert', [2, 2, 'Ordinary fixture post', 'articles', 0]],
    ['comment', 'insert', ['2_42', 2, 'Ordinary fixture post', 'articles', 0]],
    ['comment', 'insert', ['3_17', 2, 'Ordinary fixture post', 'articles', 0]],
] || $comments->ntfy->pdh->calls !== array_fill(0, 3, ['notifications', 'add', 'comment_new_article', 4]) || $comments->hooks->calls !== 3) {
    throw new LogicException('Discussion write or notification differed from the allowed threads');
}
echo "Static, attached event and character posts preserved their threads and denied writes and notifications\n";

$comments->pdh->eventVisible = true;
$comments->ntfy->pdh->calls = [];
$comments->ntfy->add('comment_new_article', 55, 'Fixture author', '/event', false, 'Fixture title', 1);
$comments->ntfy->add('calendarevent_new', 42, 'Fixture author', '/event', [4, 5], 'Fixture title');
$viewer->id = 4;
$comments->ntfy->routing = new class { public function build($page): string { return '/'.$page; } };
$comments->ntfy->time = new class { public function nice_date($time): string { return 'Fixture time'; } };
if ($comments->ntfy->pdh->calls !== [
    ['notifications', 'add', 'comment_new_article', 4], ['notifications', 'add', 'calendarevent_new', 4],
] || !$comments->ntfy->canViewStored(60) || !$comments->ntfy->canViewStored(61) ||
    array_column($comments->ntfy->getAllUserNotifications(), 'name') !== array_fill(0, 2, 'Fixture notice author Fixture event title') ||
    $comments->ntfy->createNotifications()['count'] !== 2) {
    throw new LogicException('Eligible recipient lost the existing private event delivery');
}
$comments->pdh->eventVisible = false;
if ($comments->ntfy->canViewStored(60) || $comments->ntfy->canViewStored(61) ||
    $comments->ntfy->getAllUserNotifications() !== [] || $comments->ntfy->createNotifications()['count'] !== 0) {
    throw new LogicException('Stored notification returned private content after loss of access');
}
echo "Private event comment and announcement notifications respect recipient and stored read access\n";

$wallReader = new class extends pdh_r_user {
    public $user;
    public array $privacy = ['priv_wall_posts_read' => 2, 'priv_wall_posts_write' => 2];
    public function get_privacy_settings($id) { return $this->privacy; }
};
$wallReader->user = $viewer;
$comments->pdh->wallReader = $wallReader;
$comments->in->thread = '2';
$comments->in->page = 'userwall';
$comments->pdh->writes = $comments->ntfy->pdh->calls = [];
$viewer->id = $comments->UserID = 3;
$reads = $comments->pdh->discussionReads;
$authors = $comments->pdh->authorReads;
if ($comments->Content('2', 'userwall', true) !== '') throw new LogicException('Owner-only wall returned protected discussion');
$comments->Save();
$wallReader->privacy['priv_wall_posts_read'] = 1;
$readOnly = $comments->Content('2', 'userwall', true);
if (!str_contains($readOnly, 'Synthetic wall note') || str_contains($readOnly, 'reply-trigger')) {
    throw new LogicException('Wall read-only privacy lost content or exposed the reply control');
}
$comments->Save();
$viewer->profileAccess = false;
if ($comments->Content('2', 'userwall') !== '') throw new LogicException('Denied profile returned wall data');
$comments->Save();
if ($comments->pdh->writes || $comments->ntfy->pdh->calls ||
    $comments->pdh->discussionReads !== $reads + 1 || $comments->pdh->authorReads !== $authors + 1) {
    throw new LogicException('Denied wall access reached protected read, write or notification');
}
$viewer->profileAccess = true;
$wallReader->privacy['priv_wall_posts_write'] = 1;
ob_start();
$comments->Save();
if (!str_contains(ob_get_clean(), 'Synthetic wall note') ||
    $comments->pdh->writes !== [['comment', 'insert', ['2', 3, 'Ordinary fixture post', 'userwall', 0]]] ||
    $comments->ntfy->pdh->calls !== [['notifications', 'add', 'comment_new_userwall', 2]]) {
    throw new LogicException('Permitted wall post lost its write, refresh or existing notification');
}
$wallReader->privacy = ['priv_wall_posts_read' => 2, 'priv_wall_posts_write' => 2];
$viewer->id = $comments->UserID = 2;
if (!str_contains($comments->Content('2', 'userwall', true), 'reply-trigger')) {
    throw new LogicException('The owner lost access to an owner-only wall');
}
ob_start();
$comments->Save();
if (!str_contains(ob_get_clean(), 'Synthetic wall note') || count($comments->pdh->writes) !== 2 ||
    count($comments->ntfy->pdh->calls) !== 1) {
    throw new LogicException('Owner-only wall refused its owner or notified the posting owner');
}
echo "Wall comments preserve profile access and independent read/write privacy\n";
