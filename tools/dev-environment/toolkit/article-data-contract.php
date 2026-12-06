<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('EQDKP_INC', true);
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


set_error_handler(static function (int $severity, string $message, string $file, int $line): never {
    throw new ErrorException($message, 0, $severity, $file, $line);
});

if (unserialize_noclasses(null) !== false ||
    unserialize_noclasses(serialize(['title' => 'Guild’s A & B'])) !== ['title' => 'Guild’s A & B']) {
    throw new LogicException('Optional serialized article data changed');
}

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
