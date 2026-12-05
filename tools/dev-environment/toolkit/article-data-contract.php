<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('EQDKP_INC', true);
abstract class pdh_r_generic {}
require '/workspace/core/core.functions.php';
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
