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
    public ?string $server_path = null;
    public object $env;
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

class registry {
    public static function get_const($name): string { return '/workspace/'; }
    public static function class_exists($name): bool { return class_exists($name); }
}
function register($name) { return null; }

require '/workspace/maintenance/includes/tasks/update_2000/update_2000.class.php';

$startupErrors = [];
try {
    $task = new update_2000();
    if (($task->langs['english']['update_2000'] ?? null) !== 'EQdkp Plus 2.0 Migrate from 1.x') {
        throw new LogicException('Maintenance update description changed');
    }
} catch (ErrorException $error) {
    $startupErrors[] = $error->getMessage();
}

$assets = new FixtureTemplate();
$assets->env = new class {
    public function server_to_rootpath(string $path): string { return $path; }
};
$renderAssets = new ReflectionMethod(template::class, 'implode_cssjsfiles');
foreach ([null, '/portal/'] as $serverPath) {
    $assets->server_path = $serverPath;
    foreach (['libraries/jquery/core/core.css', 'libraries/jquery/core/core.js'] as $file) {
        $absoluteFile = '/workspace/'.$file;
        try {
            $rendered = $renderAssets->invoke($assets, '', '', "\n", [['file' => $absoluteFile]]);
            if ($rendered !== ($serverPath ?? '').$file.'?timestamp='.filemtime($absoluteFile)) {
                throw new LogicException('Template startup asset URL changed');
            }
        } catch (ErrorException $error) {
            $startupErrors[] = $error->getMessage();
        }
    }
}
if ($startupErrors) {
    throw new LogicException(implode("\n", $startupErrors));
}
echo "Maintenance task construction and cold/warm CSS and JS URLs passed without PHP diagnostics\n";

require '/workspace/core/form.class.php';
require '/workspace/core/html/htext.class.php';

$form = new class extends form { public $tpl, $user, $jquery; };
$form->tpl = new class {
    public array $fields = [], $vars = [];
    public function assign_block_vars($name, $field): void { $this->fields[] = $field; }
    public function assign_vars($vars): void { $this->vars = $vars; }
};
$form->user = new class { public function lang($text) { return $text; } };
$form->jquery = new class { public function init_formvalidation(): void {} };
$form->validate = true;
$form->add_field('title', ['type' => 'text', 'lang' => 'Title', 'dir_help' => 'Review the title',
    'default' => 'Guild’s A &amp; B', 'minlength' => 3, 'maxlength' => 64, 'options' => []]);
$form->add_field('notice', ['text' => '<span>Read-only notice</span>']);
$form->output();
[$field, $notice] = $form->tpl->fields;
if (!str_contains($field['FIELD'], 'value="Guild’s A &amp; B"') || $field['FIELDID'] !== 'title' ||
    $field['HELP'] !== 'Review the title' || $notice['FIELDID'] !== '' ||
    $notice['FIELD'] !== '<span>Read-only notice</span>' ||
    !str_contains($form->tpl->vars['FORMCLASS'], 'fv_checkit')) {
    throw new LogicException('Settings-style field rendering changed');
}
echo "Form validation class and Settings-style fields rendered without PHP diagnostics\n";
