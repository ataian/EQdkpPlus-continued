"""Private synthetic fixture inputs for E3 and E4. Contains no selected data."""

import re
from xml.etree import ElementTree

PAGE_MARKER = "This is the Phase 1 synthetic article marker."
# Checked against the product's dummy game and CSS class lookup by the portless test.
DUMMY_CLASSDATA_HASH = "7340c24388ea1793a98e0f95337c4772"

SMALL = (
    "CREATE TABLE `eqdkp10_example` (`id` INT PRIMARY KEY,`value` TEXT) ENGINE=InnoDB;\n"
    "CREATE TABLE `eqdkp10_empty` (`id` INT) ENGINE=InnoDB;\n"
    r"INSERT INTO `eqdkp10_example` VALUES (1,'escaped \' quote and (,)'),(2,'two '' quotes');" "\n"
)


def maintenance_hash(checkout):
    # The synthetic fixture has neither an installed game nor active plugins.
    import hashlib

    names = sorted(path.parent.name for path in (checkout / "maintenance/includes/tasks").glob("*/*.class.php")
                   if path.stem == path.parent.name + ".class")
    serialized = "".join(f'i:{index};s:{len(name)}:"{name}";' for index, name in enumerate(names))
    return hashlib.md5(f"a:{len(names)}:{{{serialized}}}".encode(), usedforsecurity=False).hexdigest()


def style_seed(checkout, structure):
    template = checkout / "templates/eqdkp_bfa"
    package = ElementTree.parse(template / "package.xml").getroot()
    if package.findtext("folder") != template.name or not (template / "index.tpl").is_file():
        raise ValueError("the synthetic style requires its shipped layout")
    definition = structure.partition("CREATE TABLE `__styles` (\n")[2].partition("\n)")[0]
    columns = set(re.findall(r"(?m)^\s*`([a-z0-9_]+)` ", definition))
    values = {"style_name": package.findtext("name"), "style_version": package.findtext("version"),
              "template_path": template.name, "enabled": "1", "additional_fields": "a:0:{}"}
    for setting in ElementTree.parse(template / "settings.xml").getroot():
        if setting.tag in columns and setting.tag not in values:
            values[setting.tag] = (setting.text or "").strip()
    fields = ", ".join(f"`{name}`" for name in values)
    literals = []
    for value in values.values():
        encoded = value.replace("\\", "\\\\").replace("\n", "\\n").replace("'", "''")
        literals.append(f"'{encoded}'")
    return f"INSERT INTO `eqdkp10_styles` (`style_id`, {fields}) VALUES (1,{','.join(literals)});\n"


def page(checkout):
    schema = checkout / "install/schemas"
    structure = (schema / "mysql_structure.sql").read_text()
    fixture = structure + "\n" + (schema / "mysql_data.sql").read_text()
    # Keep the calendar constraint in the CREATE statement accepted by the restore parser.
    fixture = re.sub(
        r"(?m)^(\tPRIMARY KEY \(`id`\))\n\)([ \t]+DEFAULT CHARSET=[^\n]+)\n"
        r"ALTER TABLE __calendar_raid_attendees ADD UNIQUE\(calendar_events_id, member_id\);$",
        r"\1,\n\tUNIQUE (`calendar_events_id`, `member_id`)\n)\2",
        fixture,
    )
    # The installer drops the obsolete user_id version and creates the member_id version later.
    fixture = re.sub(
        r"(?m)^DROP TABLE IF EXISTS __groups_raid_members;\n"
        r"CREATE TABLE `__groups_raid_members` \(\n[^;]*?^\t`user_id` [^;]*;\n",
        "",
        fixture,
    )
    fixture = re.sub(r"(?m)^INSERT INTO `__(?:articles|article_categories|styles)`.*\n", "", fixture)
    fixture = re.sub(r"(?m)^CREATE TABLE IF NOT EXISTS ", "CREATE TABLE ", fixture)
    fixture = re.sub(r"(?m)^(DROP TABLE IF EXISTS |CREATE TABLE |INSERT INTO )`?__(\w+)`?",
                     lambda match: f"{match[1]}`eqdkp10_{match[2]}`", fixture)
    fixture = re.sub(r"(?m)^\)\s+DEFAULT CHARSET=", ") ENGINE=InnoDB DEFAULT CHARSET=", fixture)
    fixture += "\n" + style_seed(checkout, structure)
    config = {
        "plus_version": "2.3.39.0", "default_style": "1", "default_lang": "english",
        "default_locale": "C", "timezone": "UTC", "default_game": "dummy", "eqdkp_layout": "normal",
        "game_classdata_hash": DUMMY_CLASSDATA_HASH,
        "pk_known_task_hash": maintenance_hash(checkout), "pk_maintenance_mode": "0",
    }
    fixture += "\n" + "\n".join(
        f"INSERT INTO `eqdkp10_config` (`config_name`,`config_value`) VALUES ('{key}','{value}');"
        for key, value in config.items()
    )
    fixture += """
INSERT INTO `eqdkp10_article_categories` (`id`,`name`,`description`,`permissions`,`published`,`aggregation`) VALUES (1,'Phase 1 synthetic category','','a:1:{s:3:"rea";a:1:{i:1;i:1;}}',1,'a:0:{}');
INSERT INTO `eqdkp10_member_profilefields` (`name`,`type`,`category`,`lang`,`options_language`,`size`,`data`,`sort`,`enabled`,`undeletable`,`custom`) VALUES ('class','dropdown','character','uc_class','classes',3,'a:4:{s:9:"no_custom";b:1;s:7:"options";a:1:{i:1;s:7:"Default";}s:12:"options_lang";s:7:"classes";s:8:"_parents";a:0:{}}',0,1,1,0);
"""
    fixture += ("INSERT INTO `eqdkp10_articles` (`id`,`title`,`text`,`category`,`published`,`previewimage`,"
                "`tags`,`votes_users`,`page_objects`) "
                f"VALUES (1,'Phase 1 synthetic article','{PAGE_MARKER}',1,1,'','a:0:{{}}','a:0:{{}}','a:0:{{}}');\n")
    fixture += "\n".join(
        "INSERT INTO `eqdkp10_cronjobs` (`id`,`repeat_interval`,`active`,`extern`,`ajax`,`next_run`,`path`) "
        f"VALUES ('{name}',1,1,1,1,1,'core/cronjobs/');"
        for name in sorted(p.name.removesuffix("_crontask.class.php")
                           for p in (checkout / "core/cronjobs").glob("*_crontask.class.php"))
    )
    return fixture + "\n"


def make(case, checkout):
    if case == "page":
        return page(checkout)
    if case == "partial":
        return SMALL + "INSERT INTO `eqdkp10_example` VALUES (1,'duplicate primary key');\n"
    if case == "wrong-target":
        return "USE mysql;\n" + SMALL
    if case in {"good", "bad-hash"}:
        return SMALL
    raise ValueError("unsupported synthetic fixture")
