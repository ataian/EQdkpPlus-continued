<?php

if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('EQDKP_INC', true);
abstract class gen_class {
    // The production parent unregisters from a registry this isolated harness does not create.
    public function __destruct() {}
}
require '/workspace/libraries/template/template.class.php';

set_error_handler(static function (int $severity, string $message, string $file, int $line): never {
    throw new ErrorException($message, 0, $severity, $file, $line);
});

final class MissingMainLayout extends RuntimeException {}

final class FixtureTemplate extends template {
    public string $root_path = '/workspace/';
    public object $pfh;

    public function __construct() {
        $this->pfh = new class {
            public function FolderPath($name, $scope): string {
                return '/workspace/.synthetic-no-template-overrides/';
            }
        };
    }

    public function generate_error($content, $handle = false, $sprintf = '', $function = '') {
        if ($content === 'templates_error2' && $handle === 'main' && $sprintf === 'index.tpl') {
            throw new MissingMainLayout();
        }
        throw new LogicException('Unexpected template error');
    }

    public function articleLayout(string $style): string {
        $this->set_template($style);
        $this->set_filenames(['body' => 'article.html']);
        (new ReflectionMethod(template::class, 'loadfile'))->invoke($this, 'main');
        return $this->uncompiled_code['main'];
    }
}

try {
    (new FixtureTemplate())->articleLayout('eqdkp_clean');
    throw new LogicException('Legacy default did not reproduce the missing main layout');
} catch (MissingMainLayout) {
    // The old fixture selected a style absent from the checkout.
}

$layout = (new FixtureTemplate())->articleLayout($argv[1]);
if (!str_contains($layout, 'id="contentBody2"') || !str_contains($layout, '<article class="article_content')
    || !str_contains($layout, '<!-- PRE ARTICLE_CONTENT -->') || str_contains($layout, '{GBL_CONTENT_BODY}')) {
    throw new LogicException('Shipped layout did not load the article body');
}
echo "Product template loader placed the article in the shipped layout\n";

require '/workspace/libraries/less/Less.php';
require '/workspace/libraries/yuicompressorPHP/CSSmin.php';
$less = new Less_Parser();
$less->parse('@gap: 2px; .fixture { width: (@gap + 1px); }');
$minifier = new CSSmin();
$minifier->set_memory_limit('128M');
if ($minifier->run($less->getCss()) !== '.fixture{width:3px}') {
    throw new LogicException('Shipped style compilers changed the generated CSS');
}
echo "Shipped Less and CSSmin render arithmetic CSS without PHP diagnostics\n";
