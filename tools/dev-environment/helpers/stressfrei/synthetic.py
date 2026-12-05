"""Synthetic Portal and restore fixtures sourced from the committed checkout."""

import hashlib
import re
from xml.etree import ElementTree

PAGE_MARKER = "This is the Phase 1 synthetic article marker."
MEMBERS = ("Phase1Aster", "Phase1Birch", "Phase1Cedar")
ACCOUNTS = ("Phase1Importer", "Phase1Reader")
RAID = "Phase 1 synthetic raid"
# Checked against the product's dummy game and CSS class lookup by the portless test.
DUMMY_CLASSDATA_HASH = "7340c24388ea1793a98e0f95337c4772"

SMALL = (
    "CREATE TABLE `eqdkp10_example` (`id` INT PRIMARY KEY,`value` TEXT) ENGINE=InnoDB;\n"
    "CREATE TABLE `eqdkp10_empty` (`id` INT) ENGINE=InnoDB;\n"
    r"INSERT INTO `eqdkp10_example` VALUES (1,'escaped \' quote and (,)'),(2,'two '' quotes');" "\n"
)


def maintenance_hash(checkout):
    # Raid-Log-Import adds no maintenance task.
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
        "game_classdata_hash": DUMMY_CLASSDATA_HASH, "start_page": "phase1",
        "pk_known_task_hash": maintenance_hash(checkout), "pk_maintenance_mode": "0",
    }
    fixture += "\n" + "\n".join(
        f"INSERT INTO `eqdkp10_config` (`config_name`,`config_value`) VALUES ('{key}','{value}');"
        for key, value in config.items()
    )
    fixture += """
INSERT INTO `eqdkp10_article_categories` (`id`,`name`,`description`,`permissions`,`published`,`aggregation`) VALUES (1,'Phase 1 synthetic category','','a:1:{s:3:"rea";a:2:{i:1;i:1;i:3;i:1;}}',1,'a:0:{}');
INSERT INTO `eqdkp10_member_profilefields` (`name`,`type`,`category`,`lang`,`options_language`,`size`,`data`,`sort`,`enabled`,`undeletable`,`custom`) VALUES ('class','dropdown','character','uc_class','classes',3,'a:4:{s:9:"no_custom";b:1;s:7:"options";a:1:{i:1;s:7:"Default";}s:12:"options_lang";s:7:"classes";s:8:"_parents";a:0:{}}',0,1,1,0);
"""
    fixture += ("INSERT INTO `eqdkp10_articles` (`id`,`title`,`text`,`category`,`published`,`previewimage`,"
                "`alias`,`tags`,`votes_users`,`page_objects`) "
                f"VALUES (1,'Phase 1 synthetic article','{PAGE_MARKER}',1,1,'','phase1','a:0:{{}}','a:0:{{}}','a:0:{{}}');\n")
    fixture += "\n".join(
        "INSERT INTO `eqdkp10_cronjobs` (`id`,`repeat_interval`,`active`,`extern`,`ajax`,`next_run`,`path`) "
        f"VALUES ('{name}',1,1,1,1,1,'core/cronjobs/');"
        for name in sorted(p.name.removesuffix("_crontask.class.php")
                           for p in (checkout / "core/cronjobs").glob("*_crontask.class.php"))
    )
    return fixture + "\n"


def raid(checkout, passwords):
    plugin = (checkout / "plugins/raidlogimport/raidlogimport_plugin_class.php").read_text()
    tables = re.findall(r'"CREATE TABLE IF NOT EXISTS __((?:raidlogimport_)\w+) (\([^;]+;)"', plugin)
    if {name for name, _ in tables} != {"raidlogimport_boss", "raidlogimport_zone", "raidlogimport_cache",
                                       "raidlogimport_item2itempool"}:
        raise ValueError("unexpected Raid-Log-Import fixture schema")
    version, = re.findall(r"public \$version = '([0-9.]+)'", plugin)
    options = (checkout / "install/schemas/mysql_data.sql").read_text()
    auth = re.findall(r"INSERT INTO __auth_options .+ VALUES \('([a-z0-9_]+)',", options)
    grants = ", ".join(f"(10,{auth.index(permission) + 1},'Y')"
                       for permission in ("a_raid_upd", "a_logs_view", "a_logs_del", "a_extensions_man"))
    calendar_menu = hashlib.md5(b"category6", usedforsecurity=False).hexdigest()
    fixture = page(checkout)
    fixture += "".join(f"CREATE TABLE `eqdkp10_{name}` "
                       + definition.replace("DEFAULT CHARSET", "ENGINE=InnoDB DEFAULT CHARSET") + "\n"
                       for name, definition in tables)
    fixture += f"""
INSERT INTO `eqdkp10_plugins` VALUES ('raidlogimport',1,'{version}');
INSERT INTO `eqdkp10_auth_options` VALUES (900,'a_raidlogimport_dkp','N');
INSERT INTO `eqdkp10_auth_users` VALUES (10,900,'Y'),{grants};
INSERT INTO `eqdkp10_groups_user` (`groups_user_id`,`groups_user_name`,`groups_user_desc`) VALUES (3,'Synthetic members','Local fixture');
INSERT INTO `eqdkp10_groups_users` (`group_id`,`user_id`) VALUES (3,10),(3,11);
INSERT INTO `eqdkp10_events` (`event_id`,`event_name`,`event_value`,`event_added_by`,`default_itempool`) VALUES (1,'{RAID}',1,'Synthetic',1);
INSERT INTO `eqdkp10_multidkp2event` VALUES (1,1,0);
INSERT INTO `eqdkp10_raidlogimport_zone` (`zone_string`,`zone_event`) VALUES ('{RAID}',1);
INSERT INTO `eqdkp10_config` (`config_name`,`config_value`) VALUES ('mainmenu','a:1:{{i:0;a:1:{{s:4:"item";a:2:{{s:4:"hash";s:32:"{calendar_menu}";s:6:"hidden";s:1:"0";}}}}}}');
INSERT INTO `eqdkp10_config` (`config_name`,`config_value`) VALUES ('special_members','a:0:{{}}');
INSERT INTO `eqdkp10_logs` (`log_id`,`log_value`,`log_tag`,`username`) VALUES (900,'a:1:{{s:18:"{{L_NUMBER_OF_LOGS}}";i:0;}}','action_logs_deleted','Synthetic');
INSERT INTO `eqdkp10_article_categories` (`id`,`name`,`alias`,`description`,`permissions`,`published`,`aggregation`) VALUES (6,'Calendar','calendar','','a:1:{{s:3:"rea";a:1:{{i:3;i:1;}}}}',1,'a:0:{{}}');
INSERT INTO `eqdkp10_articles` (`id`,`title`,`text`,`category`,`published`,`previewimage`,`alias`,`tags`,`votes_users`,`page_objects`,`hide_header`,`index`) VALUES (13,'Calendar','&lt;p class=&quot;system-article&quot; title=&quot;calendar&quot;&gt;calendar&lt;/p&gt;',6,1,'','index_calendar','a:0:{{}}','a:0:{{}}','a:1:{{i:0;s:8:"calendar";}}',1,1);
"""
    for user_id, (name, password) in enumerate(zip(ACCOUNTS, passwords, strict=True), 10):
        # The application's login upgrades the supported salted SHA-512 format.
        password_hash = hashlib.sha512((name + password).encode()).hexdigest() + ":" + name
        fixture += ("INSERT INTO `eqdkp10_users` (`user_id`,`username`,`user_password`,`user_email`,"
                    "`auth_account`,`user_style`,`rules`) "
                    f"VALUES ({user_id},'{name}','{password_hash}','','',1,1);\n")
    for member_id, name in enumerate(MEMBERS, 1):
        fixture += ("INSERT INTO `eqdkp10_members` (`member_id`,`member_name`,`member_rank_id`,`profiledata`) "
                    f"VALUES ({member_id},'{name}',1,'{{\"class\":1}}');\n")
    for key, value in {"parser": "plus_format", "member_raid": 50, "member_display": 2, "raidcount": 0,
                       "new_member_rank": 1, "deactivate_adj": 1, "loottime": 600, "member_miss_time": 300,
                       "use_dkp": 4, "bz_parse": ","}.items():
        fixture += ("INSERT INTO `eqdkp10_config` (`config_name`,`config_plugin`,`config_value`) "
                    f"VALUES ('{key}','raidlogimport','{value}');\n")
    return fixture


def raid_log(start):
    end = start + 3600
    players = "".join(
        f'<member><name>{name}</name><class>Default</class><race>Default</race><level>1</level><times>'
        f'<time type="join">{start}</time><time type="leave">{end}</time></times></member>'
        for name in MEMBERS[:2]
    )
    return (f'<raidlog><head><gameinfo><language>english</language></gameinfo></head><raiddata><zones>'
            f'<zone><name>{RAID}</name><enter>{start}</enter><leave>{end}</leave><difficulty>0</difficulty></zone>'
            f'</zones><bosskills/><members>{players}</members><items/></raiddata></raidlog>\n')


def make(case, checkout, passwords=()):
    if case == "page":
        return page(checkout)
    if case == "raid":
        return raid(checkout, passwords)
    if case == "partial":
        return SMALL + "INSERT INTO `eqdkp10_example` VALUES (1,'duplicate primary key');\n"
    if case == "wrong-target":
        return "USE mysql;\n" + SMALL
    if case in {"good", "bad-hash"}:
        return SMALL
    raise ValueError("unsupported synthetic fixture")
