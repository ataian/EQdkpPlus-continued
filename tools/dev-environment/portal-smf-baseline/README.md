# PHP 7.4 Portal and SMF reference

Phase B of `PLAN_2.3.39_Branch-Consolidation_v3.md` at planning commit
`24d5212e878d9456c93c2f49b299327cf665af4a`. Run from a clean detached
tooling checkout and read the installed `dev/AGENTS.md`. This procedure uses
the existing rootless `devteam-stressfrei` binding.

## Donors and source selection

- M0 is `ba8cec352da9e74d9f55138f51f781369a69f97a`. T
  (`350074d4572f412624ca08ed67840ead7c84b040`) stages capture
  `088bc9d906e55e74362f37b69d718681dfb4879a`. Its inventory comparison
  deliberately requires that the M0 raid item handler differ from the served
  handler. Its projection also contains formerly active modules and its
  setup requires P0 ancestry. Those conditions describe the capture reference.
  On the M0 line, stage the exact requested commit, retain its archive layout,
  and verify committed blobs and mounted bytes. The operator requires M0
  ancestry and rejects P0 ancestry without requiring the P0 object in the checkout.
- From M0..P0, take the optional row visitor in
  `helpers/stressfrei/restore.py` from
  `462f8e2b15c680231141c5511dd2da9a4ee91a35`. The original restore visitor-free
  callers retain their contract. The PHP 8.3 application, state transition,
  installed configuration and PHP fixtures from that range stay outside
  this change.
- From P0..T, take the four-service model, PHP image and INI, restore and
  localization flow from `b3c4779943d7f59be8df6b7c983acb95fc903b0e`.
  Carry the selected DB/storage and ingress controls from
  `d86493a0f038ada2cbef2f2b08eea4ba20e0b1e2`, exact localhost admission from
  `979119df8890badbe88bead54664661cdd5b749e`, held release checks from
  `033f5388eabf33f1989b3bf3d764042c323dc0e2`, and the Apache mount symlink
  check from T. Use fresh setup and the selected origin. Retained migration
  checkpoints and applications remain with their historical operator.

The selected checkout must be canonical, owned, clean including ignored
inputs, and at the selected full SHA. Preserve any rejected local input and
repeat from a clean detached worktree. The Git archive is verified against
individual committed blobs. Its web projection excludes `tools/` and
`.github/`. The Git tree contains no per-instance configuration or media.
Apache denies direct access to `archived/`. Paths inside it remain in their
committed locations.

The two approved SQL dumps, SMF 2.0.19 capture and separate Themes
supplement use the existing pins. The operator reads those inputs, approved
media and the local SMF settings template in place. It checks capture and
archive provenance separately from the independently staged Portal files.
The database import compares exact table/row counts and protected rows
before web startup. SMF serves 2.0.19 with the imported `smfVersion` setting
at 2.0.7. The generated Portal and Forum configs use instance-specific
secrets, databases, cache directories and cookies. Application networks are
internal and mail goes to a local discard sink.

## Stage and check

Run the installed `dev/dev.sh preflight` from the owner session. Its
`test`, `check-controls` and `check` use the installed PHP 8.3 tools
binding and its registered checkout. They cannot establish this reference's
PHP 7.4 results. Keep installed launcher output private. Use the private
staged launcher below for the B controls and selected-tree syntax checks.

Choose the tooling checkout containing this guide and the product checkout
at the exact authorized revision. Both may be the same clean detached
checkout. Allocate one unused port and a disjoint private 10/8 IPv4 /24
for the four runtime networks and the portless launcher network. 18083 is reserved for the development
Portal, 18084 for the retained PHP 8.3 comparison and 18086 for the
retained baseline and its CAPTCHA exception. Use a distinct browser cookie
context for each instance in Phase C. The examples use 18091.

```sh
set -eu
umask 077
project=/home/mariko/projects/stressfrei
tooling=/absolute/path/to/clean/tooling-checkout
checkout=/absolute/path/to/clean/selected-checkout
revision=FULL_SELECTED_COMMIT_ID
port=18091
subnet=10.214.94.0/24
state=$(mktemp -d "$project/.local/portal-smf-reference.XXXXXXXX")
ops="$tooling/tools/dev-environment/portal-smf-baseline/baseline.py"
python3 -B -E "$ops" stage-launcher "$state" \
    --checkout "$checkout" --revision "$revision" --port "$port" --subnet "$subnet"
launcher="$state/image-launcher/dev.sh"
"$launcher" preflight > "$state/preflight.log" 2>&1
"$launcher" update > "$state/image-build.log" 2>&1
image=$(sed -n 's/^Active tools image: //p' "$state/image-build.log")
"$launcher" test > "$state/test.log" 2>&1
"$launcher" check-controls > "$state/check-controls.log" 2>&1
lint_status=0
"$launcher" check > "$state/check.log" 2>&1 || lint_status=$?
printf 'check exit=%s\n' "$lint_status"
```

With a session-specific Docker context missing, run the launcher or
operator command via `systemd-run --user --quiet --pipe --wait --collect
--working-directory=ABSOLUTE_CHECKOUT` in the existing owner environment.

The staged `test` enters only the baseline admission branch of the existing
clone contracts. It uses synthetic inputs and recorded calls, and starts a
portless Apache fixture to check native listener scope and held ingress. The staged
`check-controls` checks valid and invalid PHP syntax. Both lint verbs
verify the mounted source against the staged committed-tree digest at
invocation and reject changes or missing files before printing lint results.
The portless `check` prints the actual PHP version and SAPI, then reports
scope, file counts and every failing path,
returning nonzero if either scope fails. Runtime scope excludes
`archived/` and `smf-themes/` (inactive Portal code and separate theme
assets) and `tools/`. The second pass covers all tracked `*.php` under
`tools/`, including the tooling fixtures. The scan does not exercise
application behavior or lint the separately captured Forum tree. Each
launcher command has a tools-only internal network and no published port
or application dependencies.

On M0 and the Phase B tooling tree, PHP 7.4.33 lints every runtime file in
scope. Four tooling fixtures require PHP 8.3 syntax lint and account for the
expected nonzero combined result on this tree.

- `tools/dev-environment/toolkit/article-data-contract.php`
- `tools/dev-environment/toolkit/game-class-contract.php`
- `tools/dev-environment/toolkit/layout-contract.php`
- `tools/dev-environment/toolkit/raidlog-items-contract.php`

The installed portless `dev/dev.sh check` checks all five tooling fixtures
under PHP 8.3. On M0 it reports the inherited runtime failure at
`libraries/icalcreator/iCalcreator.class.php`. Compare the fixture blobs
with the selected commit before reusing that fixture syntax result.
Require `Runtime syntax passed.` and investigate any additional paths or
launcher errors before setup.

## Prepare and verify a fresh reference

Obtain the owner-approved media manifest and its independently provided
SHA-256 before setup. Use an owner-only canonical file containing a JSON
object that maps selected paths relative to project `media/` to SHA-256
digests. Include the approved news, Portal file store and MediaCenter
assets, Forum avatars and Forum attachments. Use the original relative
paths. Only the listed regular files are copied. News, the file store,
MediaCenter and avatars accept inert images and videos. Attachments stay
outside the web root. Exclude inherited config, cache, temporary and
quarantine trees. Keep approved media and both SQL dumps read-only.
Aggregate historical counts and a digest calculated from the current input
do not establish an approved media manifest. Stop if authority, a selected
file or its bytes cannot be verified.

Use the same state and immutable image ID. Keep raw logs, response bodies
and receipts in owner-only state.

```sh
ops="$state/image-launcher/helpers/operator/tools/dev-environment/portal-smf-baseline/baseline.py"
python3 -B -E "$ops" prepare "$state" "$image"     --media-manifest "$approved_manifest" --media-manifest-sha256 "$approved_manifest_sha256"     > "$state/prepare.log" 2>&1 || exit
for step in start-db restore start-web activate smoke provision adapt-localhost; do
    python3 -B -E "$ops" "$step" "$state" "$image" > "$state/$step.log" 2>&1 || exit
done
```

`prepare` checks the staged image identity and the selected clean checkout
again. It prevalidates both pinned SQL streams without issuing SQL and
requires approved media before creating the runtime tree. Keep the approved
manifest and its trusted digest available. The project identity is derived
from the exact state directory.
Each DB has its own volume and private network. The restore runs once and
keeps `db-admission.json` and the original restore receipts. Each archive uses a
distinct socket-only importer with CREATE, INSERT and SELECT confined to the
selected schema. The original compressed inputs stay unchanged. The shared
archive scanner admits validated table definitions and rows and skips dump
administration on the empty target. The operator verifies the grant,
session identity, empty schema, exact counts and protected rows.
`start-web` verifies the initial media file set and held HTTP admission. Only ingress publishes at
`127.0.0.1:PORT` and admits the exact `localhost:PORT` Host. The app has no
published port. Its Apache listener binds only app loopback and the
ingress-facing web address. Before readiness opens, the operator verifies
effective listening sockets, the ingress-to-app and app-to-database
connections, and rejection of app HTTP from each database network. It
also verifies mount identities and mounted config and source bytes,
network membership, peer writable storage separation, delivery containment
and native Portal/Forum startup with PHP 7.4.33.

`activate` localizes the fresh origin while ingress is held. Each release
passes backend smoke while held, then runs the first host-ingress smoke.
If that smoke fails, the operator closes readiness again and reports the
failure. Standalone `smoke` is read-only.
`adapt-localhost` verifies the fresh localization and records the exact
origin in `localhost-verified.json`. `provision` writes two disposable
paired test accounts to the isolated databases and an owner-only
`credentials/team-vault-handoff.json`. Report the chosen origin, selected
commit and a private state reference to Brann. Brann verifies the vault
entries against the exact origin and the eventual C candidate before
browser work. Phase B uses only the documented HTTP startup checks.
For the example the Portal is `http://localhost:18091/eqdkp2/` and the
Forum is `http://localhost:18091/forum/`.

## Restart

Run from the owner session with the original state and immutable image ID.
The staged operator uses the private source projection. A source checkout
switch or retirement of a temporary branch does not select different
served files.

```sh
python3 -B -E "$ops" restart "$state" "$image" > "$state/restart.log" 2>&1
python3 -B -E "$ops" smoke "$state" "$image" > "$state/smoke-after-restart.log" 2>&1
```

Restart first closes the gate and stops the owned ingress. It verifies
enrolled container and mount identities and the database directory inodes.
For stopped databases it checks the existing volume through a networkless,
read-only mount. It starts or restarts only the enrolled containers. It
verifies both paired account identities and required access against the
checkpoint before reopening. Portal credentials can transition from the
seeded format to a native hash. The running PHP 7.4 app verifies the saved
disposable password against that hash. Native SMF logout can rotate the
cookie salt. Restart checks the Forum member ID, password digest and
access. The handoff file is independent of the persistence check.

Use `stop` with the same operator, state and image when a documented stop
is authorized for this exact instance. It stops the verified services and
preserves the resources, storage and receipts. The ordinary `restart`
sequence also recovers this stopped instance.

An interrupted restore stays held and single-use. Preserve its evidence.
After interrupted activation or provisioning, `restart` recovers the
verified runtime in held mode. Resume the indicated `activate` or
`provision` on that same instance. Activation rechecks and finishes the
local configuration. Provision uses the original private plan and verifies
existing records before writing only missing records. An in-flight
`provision-write-pending.json` receipt is cleared only after the admitted
SQL session reports successful completion. If it survives interruption,
provisioning holds ingress and refuses another mutation. Preserve the
receipt, state and logs for reconciliation of the original write, including
the Forum member count, before authorizing any retry. If the completed
provision fingerprint exists, `provision` verifies the saved records and
can republish a missing handoff without provisioning again. Keep ingress
held on missing enrollment or persistence evidence, protected input drift,
or inconsistent records. Preserve the state and reconcile the existing
receipts before another mutation. Never replay restore or replace volumes
to recover.

For an independent setup allocate a new state directory, free port and
disjoint /24. Keep existing Portals and their state undisturbed.
