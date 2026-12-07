# Stressfrei PHP tools and local Portal clone

Installed tooling `@INSTALL_REVISION@`. Development state enrollment `@CANDIDATE@`. Run the launcher from the clean candidate checkout at `@CHECKOUT@` on the existing `devteam-stressfrei` binding. Shaw operates the local install and journey. Harrison reviews the commit and evidence independently.

## Portless PHP tools

```sh
@PROJECT@/dev/dev.sh update
@PROJECT@/dev/dev.sh test
@PROJECT@/dev/dev.sh check
```

`update` builds and activates the PHP 8.3 tools image through the bound launcher when a new tools image is needed. `test` and `check-controls` use the tools container to verify PHP 8.3 capabilities, valid and invalid PHP syntax, and missing-tool detection. `check` lints the bound checkout's committed HEAD. Record its actual status. The launcher validates a private read-only source projection for each commit. Local edits, untracked files and the instance credential file `libraries/twitter/twitter.config.php` stay out of the tools container. Routine tools use an ephemeral writable cache and a tools-only Compose project with its own internal `api` bridge, with no Portal dependencies, host cache, private checkpoint mounts or published ports. Use the launcher for all project toolchain commands.

## Default local Portal setup

Use the approved snapshot and raid export on the owned local test installation. The operator resolves each input by its pinned SHA-256 and records the paths privately in `@PROJECT@/.local/portal-state-php83/inputs.json`. Tools and MariaDB publish no ports. Portal alone publishes TCP `127.0.0.1:18083`. The launcher verifies candidate and state ownership. Apache gates requests on verified setup and protects private files. Portal handles sign-in and import permissions.

From the exact installed candidate checkout, run `@PROJECT@/dev/dev.sh preflight` and `@PROJECT@/dev/dev.sh test`. Run the following setup once on fresh owned state with the authorized listener free. Stop if the candidate, ownership, or port scope differs.

```sh
(
set -e
ops=@PROJECT@/dev/helpers/stressfrei/portal_ops.py
launcher=@PROJECT@/dev/dev.sh
python3 -B -E "$ops" prepare
python3 -B -E "$ops" before-start
if "$launcher" start; then
    python3 -B -E "$ops" isolation
else
    start_status=$?
    python3 -B -E "$ops" start-readback || :
    exit "$start_status"
fi
python3 -B -E "$ops" arm
"$launcher" restore
"$launcher" verify-restore
python3 -B -E "$ops" activate
python3 -B -E "$ops" smoke
)
```

The operator checks live network membership, mounts, DB health, requested and effective ports, protected files and cross-network TCP/DNS controls. Both launcher restore verbs resolve and stream the pinned snapshot through the same owner gate. The matching operator commands delegate to those verbs. The launcher holds the lifecycle lock across worker execution and owner readback. It requires closed readiness and the DB container and schema directory identity recorded during `arm`. The worker connects to that container's internal DB address and checks server identity and emptiness in the write session. A failed write attempt leaves setup closed. The comparison worker checks the target, table set and exact counts in one session. Full verification requires the owner's read-only archive predicate counts and final DB identity check before it records completion. Restore tools mount the importer credential and writable worker checkpoints alongside read-only code and helpers. The owner-side identity and archive readback records stay outside those mounts. Activation disables cron and removes visibility from the built-in WoW Progress and Latest Forum Posts widgets before opening Portal. The forum dependency stays excluded.

An ordinary restart uses `stop`, `dev.sh start`, then `reopen`. Direct `dev.sh start` also closes application readiness before Compose can change services. `reopen` checks the DB against the original owner-side identity record and verifies safe configuration before serving traffic. Restart does not run restore or replace the identity record. Leave readiness closed and inspect the owned state after a missing or changed identity, or a failed or interrupted restore.

Record `preflight`, `test`, `start`, `restore`, `verify-restore` and the scoped lifecycle results against the exact candidate. Keep isolated portless and recorded fixture evidence distinct from a live restore. The normal start binds a fixed port. While a retained clone owns it, only run separately staged checks whose binding, mounts, and resources are isolated from that clone. A staged preflight verifies model configuration without starting services.

## Switch the retained development Portal to an exact revision

Use the existing owner session, the running released development Portal and exclusive use of the registered checkout. Check `dev.sh help` for `switch SELECTOR`. On a clean checkout at the intended commit, run:

```sh
(
set -eu
cd @CHECKOUT@
revision=$(git rev-parse --verify HEAD)
@INSTALL@/dev.sh preflight
@INSTALL@/dev.sh switch "$revision"
python3 -B -E @INSTALL@/helpers/stressfrei/portal_ops.py smoke
)
```

The full commit ID must match checkout HEAD, descend from the installed tooling revision and use the same rendered runtime inputs. `switch` verifies the old and new projections, the managed document links, the existing healthy database and the owner-side restore evidence. It closes readiness and recreates only the app and ingress when the revision changes. It verifies the effective mount, source label, loopback listener and retained evidence before recording the selection and reopening. Record both `Revision` lines and the smoke result. `start` and `reopen` require the selected clean checkout for an ordinary restart. The first Portal request can run the selected application's usual version handling on the retained development database.

Fresh `prepare` records the initial selection. Retained `start`, `reopen` and `switch` require the persisted `selected-source` file, including at the enrollment commit with readiness closed. `reopen` verifies the complete managed document tree against the selected commit.

On a rejected input before the window, preserve it and verify the intended commit in a clean detached worktree. The live command requires the registered checkout to pass its own guards. On ownership or readback drift, stop. The launcher publishes `revision-switch-pending` with the old and target commits in the private development owner-checks directory before closing readiness. A publication failure before the receipt exists leaves the previous selection ready. After verification, the launcher records the selection and moves the receipt to `revision-switch-last` before releasing readiness.

Retain the receipts, both projections, the staged install bundle and the original DB evidence. Acquire the existing lifecycle lock before recovery and stop if a mutation still holds it. If a pending receipt exists and the previous revision is still ready, verify the previous selection, live projection, managed document links, DB and restore evidence against the before result. Archive the pending receipt under the lock before retrying. If readiness is closed, leave it closed during recovery. Verify DB and restore evidence against the recorded before result, then reconcile only the managed document links and app/ingress in this project against the recorded projection. A finalized selection with closed readiness can use the guarded `reopen` after verifying the last receipt. Use the staged rollback inputs for a verified installation rollback. Application-level changes already committed to the DB require separate review before reverting source.

## PHP 8.3 comparison

The development launcher uses the `-php83` Compose project and `@PROJECT@/.local/portal-state-php83`. The reference uses `stressfrei-php83-main` and `@PROJECT@/.local/portal-state-php83-main`. Use the selected root for its `inputs.json`, `approved-raid.xml`, `attendance-preview.json` and credentials. Preserve the legacy project, `.local/portal-state` and its checkpoints in place. Use the existing owner session where the bound Docker Context resolves. A launcher preflight verifies the model. The installed guide revision and publication readback establish the matching installation.

Use the original committed environment at `84058d85734d8b8d0df2ddb25b945d3e6218bc84` for the dedicated reference assets. The loopback port is 18084 and the product source stays pinned to `ba8cec352da9e74d9f55138f51f781369a69f97a`. Run the following on fresh reference state and a free listener. After scoped teardown, `--reuse-reference` compares the existing render with a private committed render and reuses it on an exact match. If it differs, stop. The same committed renderer with `--reference-port 18084` and an unused destination under an owner-only staging directory can stage the assets for inspection.

```sh
(
set -eu
project=@PROJECT@
checkout=@CHECKOUT@
reference="$project/.local/php83-main/runtime"
setup_commit=84058d85734d8b8d0df2ddb25b945d3e6218bc84
stage=$(mktemp -d "$project/.local/php83-reference-render.XXXXXXXX")
git -C "$checkout" show "$setup_commit:tools/dev-environment/render.py" > "$stage/render.py"
python3 -B -E "$stage/render.py" \
    "$project" "$checkout" "$setup_commit" "$reference" --reference-port 18084 --reuse-reference
ref_ops="$reference/helpers/stressfrei/portal_ops.py"
for action in prepare start-reference isolation arm restore verify-restore activate smoke; do
    python3 -B -E "$ref_ops" "$action"
done
)
```

`start-reference` uses direct Compose on the verified rootless binding with `--env-file /dev/null -p stressfrei-php83-main -f @PROJECT@/.local/php83-main/runtime/compose.yaml up -d --no-build -- portal`. The operator supplies the acquired image and the exact read-only projection through the manifest's interpolation variables. It checks project ownership, mounts and effective ports and streams restore through that project's portless worker. The reference has no launcher installation. Use the reference operator for its guarded Compose lifecycle.

Reference `arm` publishes restore approval after enrolling the verified datadir and schema. If enrollment fails before a restore attempt, leave readiness closed and retry `arm` on the same verified target. The operator keeps matching identity records and can recover an older partial approval when enrollment is missing. Both reference restore verbs require matching storage enrollment before admitting the worker. Stop on identity drift or a recorded restore attempt.

On each released comparison instance, run `provision-member` and `provision-importer` once through its operator. The selected state's private credentials directory holds `member.json` and `browser.json` with mode 0600. Before release, activation retires inherited API credentials and assigns distinct instance-local replacements. Activation and reopen check the retirement record and current credential invariants. Each operator's `diagnostics` action issues the existing homepage request over loopback inside its app container with a temporary owner-only control. It verifies that the served Apache/PHP response omits the fixed warning and deprecation and that both reach the instance's private PHP log. The action reports only the result.

Open both Portals in separate contexts in the existing on-host browser. Sign in with each member's local account, open the calendar, then open that member's own profile. Before the gate, post one synthetic text marker to the reference member's own profile wall. Reload that profile and verify the marker once. Reload the development member's own profile and verify its original wall and signed-in session. Keep the marker until both restart comparisons finish. Remove it using the reference wall's delete control, reopen both profiles, and verify that both walls have returned to their starting conditions. Keep session IDs, credentials, response bodies and source data out of evidence.

### Phase 6 prepared accounts

Use fresh owned state for each side. Stage the development render with `--prepared-accounts --enrollment FULL_COMMIT_ID`, using the new environment commit as its own enrollment. Pass both options to the new publication capture and readbacks. Stage and verify the rollback render and toolkit with the prior install's original enrollment. Stage the dedicated reference render from the new environment commit with `--prepared-accounts --reference-port 18084`. This still selects the frozen reference product. The renderer verifies that the new environment commit matches the approved development product outside `tools/dev-environment/`.

Verify the two old instances with their installed operators while they are still running. Confirm the snapshot pin, the exact cleanup file and the two staged replacement models before retiring either instance. Resolve any conflict between the cleanup acceptance criterion and the layout reference documented in the cleanup SQL before starting either replacement. Use the old operators' scoped `stop` and `teardown` actions. Preserve the verified prior reference render with the private rollback inputs, then materialize the staged reference at its dedicated runtime path with the same renderer options and `--reuse-reference`. Keep the snapshot and private XML inputs in place.

Run the existing development and reference setup sequences through `activate` and `smoke`. Activation applies the pinned Portal cleanup once on each enrolled, verified original restore while public readiness is closed. It requires the inherited Mobile layout 3 middle slot 0 reference to missing module 63, rejects additional dangling or removed-module references, and checks the same invariant after cleanup and normal startup before atomic publication. Startup is confined to application-container loopback until that check passes. Keep the private owner receipts. Compare the two `prepared-accounts-started` receipts privately and report only whether they match. Run the existing diagnostics and host loopback checks on both sides. Skip the provision, sign-in, wall and raid steps for this mode. Confirm both ordinary login pages in the existing on-host browser without signing in.

Use the native restart sequences with matching operators. `reopen` checks the same DB identity, prepared layout invariant, safety settings and original setup receipts. Restore and cleanup remain single-use.

### Phase 6 retained sign-in retirement

The v14 transition belongs to the two stopped Phase 6 instances from the original setup. Keep their enrolled database and schema identities, mounts, owner markers and restore and cleanup receipts. Verify them and the exact installed before-state before publication. Stage the development and reference models with `--prepared-accounts --retained-prepared`. Pass `--enrollment 36255d300f41e080df62acdec1d43aa49e9b08be` for the development render and publication. Use the original reference port and frozen product. Keep the prior reference render with the rollback inputs before publishing the replacement at its dedicated path.

Stage the retained toolkit with `--revision-switch --retained-start`. After staged installation and exact readback, run the development operator's `select-retained-prepared` while stopped, then `dev.sh start`. Under its lifecycle lock the launcher verifies the enrolled database, schema and resolved image, starts that exact container by ID, and starts the app and ingress with dependency reconciliation disabled. Run the dedicated reference operator's `start-retained-reference`. Both starts keep readiness closed. Run `isolation` on each. Preserve the existing run 140 pair receipt. It records the completed sign-in retirement on the two enrolled clones.

From the clean candidate checkout run `python3 -B -E tools/dev-environment/toolkit/retained_release.py release-prepared-pair BUNDLE BINDING`. It holds both owner locks and adopts the original retirement receipt only after a fresh closed readback on both targets. The release checks the pinned authentication and factor settings including exact presence, protected accounts and permissions, completed sign-in retirement, layouts and cleanup totals. Keep the private bundle and receipts. After successful publication run `smoke` and `diagnostics` on each. Repeat `readback-prepared-pair` after the guarded reciprocal restart and before any sign-in. Ordinary reopening verifies the release receipt and preserves newly issued Remember Me state. The pair readback requiring cleared remembered keys is for pre-handover verification.

The private pair release receipt commits before either readiness link becomes visible. Readiness links are staged outside the managed document roots. If publication is interrupted, rerun `release-prepared-pair` with the same bundle and binding before handover. Under both locks it verifies the receipt and matching visible gates, moves the receipt to its private recovery path, and closes the gates. Ordinary reopen stays blocked until fresh pair verification restores the committed receipt.

The one-time `retire-prepared-pair` action is for an authorized pair that has yet to retire inherited sign-in state. The native transaction matches the planned protected rows, unrelated sessions and inherited write set before mutation, then checks the exact result before committing. After an interruption the pending receipt permits read-only verification of the committed side under both owner locks. An unverified attempt keeps both instances closed for scoped owner recovery. Completed retirement is single-use.

Run the native MariaDB cleanup admission contract through an isolated staged launcher's `test` verb. Use the clone lifecycle contract's `--native-cleanup-fixture` output as the test command and a dedicated, network-disabled `mariadb:10.11` fixture with a disposable datadir. Share only its fixture socket directory at `/workspace/fixture-socket`. The test checks the socket-only server setting and verifies unchanged sentinel rows on both wrong schema and wrong server rejection before running the ordinary control. Use the bound operator to verify fixture ownership before cleanup.

For the sign-in retirement contract use `--native-signin-fixture` through the isolated staged launcher's `test` verb, with the same socket-only fixture model and a fresh disposable `portaldev` schema. The contract checks native wrong-target refusal, rollback on protected-row drift, read-only recovery, and ordinary password and opt-in Remember Me using fixture data.

To resume a reference stopped by its operator, use the reference operator's `resume-reference` action. It checks the stopped mounts and listener configuration and matches the datadir and schema using a read-only bind before starting MariaDB. It starts the existing containers in the dedicated reference project and uses neither a restore nor a new database. Run `smoke` after resume. Fresh reference setup records the datadir during `arm`. For an earlier setup with the original DB still running and verified, run `record-reference-storage` once before the first guarded stop to add the datadir record against that original schema identity.

### Reciprocal restart

Shaw runs these two blocks separately from the clean installed development checkout in the bound owner session. Phase 6 uses guest readiness and peer gate readbacks only. Confirm the ordinary guest pages in the existing browser. For other modes keep both member contexts open on their profiles. The first block checks the reference while the development launcher restarts.

```sh
(
set -eu
launcher=@PROJECT@/dev/dev.sh
dev_ops=@PROJECT@/dev/helpers/stressfrei/portal_ops.py
ref_ops=@PROJECT@/.local/php83-main/runtime/helpers/stressfrei/portal_ops.py
evidence=$(mktemp -d @PROJECT@/.local/php83-peer.XXXXXXXX)
python3 -B -E "$ref_ops" gate-readback > "$evidence/reference-before"
python3 -B -E "$dev_ops" stop
"$launcher" start
python3 -B -E "$dev_ops" reopen
python3 -B -E "$ref_ops" gate-readback > "$evidence/reference-after"
cmp "$evidence/reference-before" "$evidence/reference-after"
printf 'Reference readbacks match in %s\n' "$evidence"
)
```

For other modes, reload the reference profile in its existing browser context before running the second block. Verify that the member remains signed in, the marker still appears once and the reference readbacks match. Stop after any failed command or drift.

```sh
(
set -eu
dev_ops=@PROJECT@/dev/helpers/stressfrei/portal_ops.py
ref_ops=@PROJECT@/.local/php83-main/runtime/helpers/stressfrei/portal_ops.py
evidence=$(mktemp -d @PROJECT@/.local/php83-peer.XXXXXXXX)
python3 -B -E "$dev_ops" gate-readback > "$evidence/development-before"
python3 -B -E "$ref_ops" restart-reference
python3 -B -E "$dev_ops" gate-readback > "$evidence/development-after"
cmp "$evidence/development-before" "$evidence/development-after"
printf 'Development readbacks match in %s\n' "$evidence"
)
```

For other modes, reload the development profile in its existing browser context before accepting the second result. Verify that the member remains signed in and the original wall and peer readbacks match, then remove the synthetic marker. Keep both Portals available.

## Retained release for the logging correction

This procedure applies to the logging-only release from `f85beacecbbd1cddf30cc926c7321069dc053f64` to `76f5ded1858c1a999e785b058eaa0c1919e4267b` and its rollback. It requires the same installed runtime model. Run the transition script from this procedure's clean checkout in the owner session on the existing binding. Stage both exact historical renders and toolkits using each revision's committed staging scripts, with the old assets in `rollback-render` and `rollback-toolkit`, the target assets in `render` and `toolkit`, and the owner-only bundle directly in `@PROJECT@/.local`. The dedicated capture validates the original installation, both historical renders and their common pinned toolkit. Use the captured bundle and approved engine binding for both directions.

```sh
transition=@CHECKOUT@/tools/dev-environment/toolkit/retained_release.py
python3 -B -E "$transition" capture "$bundle" "$binding"
```

Reuse a verified capture for this pair if the bundle already has one. Before the window, confirm the owned exact source projections for both target revisions are already present from their documented setup. Each transition verifies its target projection before closing Portal. If a projection is absent or has drifted, stop and handle it separately before scheduling the release.

Shaw schedules the window and coordinates exclusive use of the clone. Budget five minutes for Portal and readiness interruption and five additional minutes for rollback. These are estimates. MariaDB stays running. Wait for authorization to use the live clone before running the transition.

```sh
(
set -e
checkout=@CHECKOUT@
ops=@PROJECT@/dev/helpers/stressfrei/portal_ops.py
test "$(git -C "$checkout" branch --show-current)" = dev/portal-clone-testing || exit 1
procedure_commit=$(git -C "$checkout" rev-parse --verify HEAD) || exit 1
python3 -B -E "$transition" apply "$bundle" "$binding" || exit 1
postcheck_status=0
if git -C "$checkout" switch --detach 76f5ded1858c1a999e785b058eaa0c1919e4267b &&
    python3 -B -E "$ops" smoke &&
    attendance=$(python3 -B -E "$ops" attendance-delta); then
    case "$attendance" in
        'Raid and attendance baseline unchanged') ;;
        'Raid or attendance state differs from baseline') postcheck_status=3 ;;
        *) postcheck_status=1 ;;
    esac
else
    postcheck_status=1
fi
git -C "$checkout" switch dev/portal-clone-testing || exit 1
test "$(git -C "$checkout" rev-parse --verify HEAD)" = "$procedure_commit" || exit 1
case "$postcheck_status" in
    0) printf '%s\n' 'Raid and attendance baseline unchanged' ;;
    3) printf '%s\n' 'Raid or attendance state differs from baseline' >&2 ;;
    *) printf '%s\n' 'Retained release postchecks could not confirm an unchanged baseline' >&2 ;;
esac
exit "$postcheck_status"
)
```

`bundle` and `binding` are the canonical absolute paths of the captured bundle and the private mode-0600 binding file. The installed historical operator requires the exact target checkout for its postchecks. The running Portal uses its verified projection during the temporary detached checkout. Keep exclusive use of the checkout until it returns to the procedure commit. The transition checks the DB against the existing retained identity from the prior restart. It records that identity, original restore checkpoints, private account-file metadata and pre-import attendance before closing Portal. It uses the staged installer, recreates Portal alone, checks mounted PHP config bytes and the closed and protected HTTP responses, and compares the recorded state before reopening. The original restore checkpoints stay in place.

A successful postcheck requires the explicit unchanged-baseline result. Exit 3 means the attendance check observed drift. Preserve the observed state and the bundle for scoped recovery. The documented rollback requires the recorded pre-import state, so stop the transition on confirmed drift.

If publication or release fails after the recovery record is created, or if a postcheck errors or yields no verified result, keep the same bundle. Confirm that `dev/portal-clone-testing` is back at the original clean procedure commit, including after any interruption during the detached postchecks, then run the guarded rollback:

```sh
python3 -B -E "$transition" rollback "$bundle" "$binding"
```

Rollback requires a complete verified old or new installation and the recorded clone identity and pre-import state. It restores the prior installed assets when needed and verifies the prior Portal and its protections before reopening. If either install readback fails to establish a complete known revision, or if retained identity has drifted, leave the state available for scoped recovery and report the failure. The old installation's ordinary launcher restart still requires its matching checkout revision. The procedure never calls prepare, restore, activate, provision or teardown.

## Browser import and handover

Use a fresh private browser, an authorized local account and one importer at a time. Keep credentials, cookies, session URLs, data values and response bodies out of evidence. The team and the Portal run on the same host: open `http://127.0.0.1:18083/` directly in the local browser.

Verify a Portal response at that loopback endpoint.

1. If setup needs a local test importer, run `python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py provision-importer`. Read the private sign-in file in the owner session and enter the values directly in the approved browser. Confirm sign-in and open Raid-Log-Import from the administration menu. Open the source form and select `EQdkpPlus XML Format`.
2. Before the authorized submission, run `python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py attendance-before` if no baseline exists. If it was already recorded, require `attendance-delta` to report an unchanged baseline and keep the original file. Immediately before loading the XML, run `python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py raid-export`. It resolves a unique pinned export and verifies the exact bytes of the read-only private input copy. Paste only the checked contents of `@PROJECT@/.local/portal-state-php83/approved-raid.xml` without editing them, then submit once. Stop if verification fails. Confirm the intended event and time and every character match in the preview. Stop before saving if any match is ambiguous. If Items returns HTTP 500 or save is ambiguous, use `attendance-delta` to check persisted state. Preserve the instance, report the failure and stop before any retry.
3. Save once and reopen the saved raid in Raid Management. Privately record the reviewed event ID, Unix raid timestamp and matched member IDs from the preview, and the reopened raid ID, in `@PROJECT@/.local/portal-state-php83/attendance-preview.json` with file mode 0600. The keys are `event_id`, `raid_date`, `members` and `raid_id`. Run the same helper with `attendance-after` to compare the preview with stored results and check unrelated raid and attendance rows. Report the comparison without source values.
4. Keep this instance and the saved raid live through Max's test. Record the candidate, the verified access route and what the saved raid demonstrates. Wait for Max's explicit completion before scoped stop and teardown.

```sh
python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py stop
python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py teardown
```

Teardown verifies absence of the TCP 18083 listener, owned Compose resources, the run-owned canary and private test state, then verifies both pinned input fingerprints. Stop on ownership or binding drift. The prior synthetic browser journey and its standalone `v7-contract.py` and `helper-contract.py` rehearsals belong to their original revisions. The current launcher test uses synthetic inputs only for focused controls. Its results cannot satisfy a clone restore or browser import.

## Installation

Use `render.py` on the exact Git commit, `toolkit/stage.py` with toolkit pin `889654e965d2848d9b3c025aed13b105387333e2`, and the staged installer. In the private bundle keep the new `render` and `toolkit`. Read the previous commit from the installed guide and use that revision's committed `render.py` and toolkit staging scripts to build `rollback-render` and `rollback-toolkit`. The previous install's verified staging artifacts can also supply both directories. Run `toolkit/publication.py capture` with the project root, candidate commit, bundle and the manifest digests in directory order `render`, `toolkit`, `rollback-render`, `rollback-toolkit`. Capture checks the prior bytes and modes against the current install. Use `before/approved-before.json` and the existing engine binding for the installer, then run `readback` with the same arguments on success.

For a switch-enabled installation, pass `--enrollment FULL_COMMIT_ID` to `render.py` and to each `publication.py` invocation. Use the enrollment commit from the verified installation. Stage the new toolkit with `--revision-switch`. A retained installation must already have a verified selector. If it is missing, stop for scoped ownership recovery. Preserve the verified prior render and toolkit for rollback. The enrollment remains the origin of the DB and restore records after the selected source changes. The reference render uses its original setup revision and dedicated guide procedure.

If installation reports a failure, retain its output and run `rollback-readback` to check whether the prior install is intact. If that check fails and `readback` verifies the complete candidate replacement, run the installer from `rollback-toolkit` with `rollback-render`, `before/rollback-before.json` and the same binding, then run `rollback-readback` again. If neither readback verifies, retain the state for scoped recovery. Keep binding contents out of evidence.
