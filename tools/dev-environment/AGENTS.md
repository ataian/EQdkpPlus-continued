# Stressfrei PHP tools and synthetic Portal

Installed candidate `@CANDIDATE@`. Run the launcher from the clean candidate checkout at `@CHECKOUT@` on the existing `devteam-stressfrei` binding. Shaw operates the local install and journey. Harrison reviews the commit and evidence independently.

## Portless PHP tools

```sh
@PROJECT@/dev/dev.sh update
@PROJECT@/dev/dev.sh test
@PROJECT@/dev/dev.sh check
```

`update` builds and activates the PHP 8.3 tools image through the bound launcher. `test` and `check-controls` use the tools container to verify PHP 8.3 capabilities, valid and invalid PHP syntax, and missing-tool detection. `check` lints the bound checkout's committed HEAD. It is expected to expose the inherited syntax failure at `libraries/icalcreator/iCalcreator.class.php`. Record its actual status and investigate any additional failures. The launcher mounts a private read-only source projection for each commit. It verifies a cached projection against that commit's filtered archive and rejects drift. Local edits and untracked files stay on the host. The instance credential file `libraries/twitter/twitter.config.php` is excluded from all source projections and lint selection. The private source cache is separate from disposable Portal state. These commands have no Portal or DB dependency and require no synthetic credentials or Portal state. The tools container joins only the internal `api` bridge and publishes no port. There is no standalone PHP product build. Use the launcher for all project toolchain commands.

## Optional synthetic Portal

Use disposable synthetic state. Tools join the internal `api` bridge, MariaDB joins the internal `db` bridge, and Portal joins both plus the `default` ingress bridge. Portal alone publishes TCP `127.0.0.1:18083` to its port 80. Apache checks the Host header, gates startup on fixture readiness and protects non-public files. Portal handles routing, sessions, forms and authorization. Source is read-only. App data and the synthetic database can be written by Portal. The app DB user has schema DML and table-specific DROP for the Raid-Log-Import cache's TRUNCATE. Real archives, operational records and real credentials are excluded.

After local installation and readback, run these steps from the candidate checkout.

```sh
(
set -e
ops=@PROJECT@/dev/helpers/stressfrei/portal_ops.py
launcher=@PROJECT@/dev/dev.sh
cleanup_failed_journey() {
    status=$?
    [ "$status" -ne 0 ] || return 0
    python3 -B -E "$ops" stop || :
    python3 -B -E "$ops" teardown || :
    exit "$status"
}
python3 -B -E "$ops" prepare synthetic || exit "$?"
trap cleanup_failed_journey EXIT
python3 -B -E "$ops" before-start || exit "$?"
if "$launcher" start; then
    python3 -B -E "$ops" isolation || exit "$?"
else
    start_status=$?
    python3 -B -E "$ops" synthetic-start-readback || :
    exit "$start_status"
fi
python3 -B -E "$ops" arm
python3 -B -E "$ops" fixture raid
python3 -B -E "$ops" restore
python3 -B -E "$ops" verify-restore
python3 -B -E "$ops" activate
python3 -B -E "$ops" smoke
)
```

The operator checks live network membership, requested and effective ports, the host listener, mounts, DB health, protected-file responses, non-loopback negatives and bounded cross-network TCP/DNS controls. If `start` fails, run `synthetic-start-readback` once before scoped stop and teardown. Record requested and effective bindings or their unavailability. If `isolation` fails, retain the readback and clean up before arming. Activation verifies safe settings before releasing the Portal. The loopback smoke confirms the fixture article marker and unchanged cron state.

Run the browser journey with one importer at a time. Use private browser contexts and keep login values, cookies and session URLs out of evidence.

1. Read the generated synthetic sign-in values locally from `@PROJECT@/.local/portal-state/credentials/browser.json`. Open `http://127.0.0.1:18083/`, sign in as the importer, open Calendar, then use the administration menu's Raid-Log-Import entry. Confirm the session persists and the source form button reveals the log editor.
2. Select `EQdkpPlus XML Format` and submit `@PROJECT@/.local/portal-state/raid.xml`. Review the matched raid and members, save, and reopen the saved raid link in Raid Management. Confirm `Phase1Aster` and `Phase1Birch` once each and no `Phase1Cedar`. Record the scoped persisted readback before import, after save, and after each negative check with `python3 -B -E @PROJECT@/dev/helpers/stressfrei/portal_ops.py attendance`.
3. Submit malformed XML in a fresh import attempt. Confirm app rejection and unchanged readback. In a separate browser context sign in as the reader and open the ordinary import route. Confirm app permission denial and unchanged readback.

If the existing authorized SSH route is available, run the same synthetic journey with a local forward while the stack is live. Use the verified login target from the existing route. Using 18083 on the client preserves the application's approved Host header.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18083:127.0.0.1:18083 <existing-ssh-target>
```

On the authorized client, request `http://127.0.0.1:18083/index.php?a=1` through the forward and verify the synthetic article marker without recording response bodies. Close the SSH session. If the route is unavailable, record the client-to-SSH-to-development-host segment as untested.

```sh
python3 -B -E "$ops" stop
python3 -B -E "$ops" teardown
```

Run the scoped stop and teardown after any failed Portal step once the synthetic state is proven owned. Teardown must verify there is no TCP 18083 listener on any host address and that owned Compose resources, the separate run-owned canary and private test state are absent. Stop on ownership or binding drift.

## Installation

Use `render.py` on the exact Git commit, `toolkit/stage.py` with toolkit pin `889654e965d2848d9b3c025aed13b105387333e2`, and the unchanged staged installer. In one private bundle keep `render`, `toolkit` and `rollback-render` from the previously installed revision. Run `toolkit/publication.py` with `capture` and then `readback` using the project root, commit, bundle and the three verified manifests in that order. For the installer use `before/approved-before.json` and the existing engine binding. If rollback is needed after a completed install, use `rollback-render` and `before/rollback-before.json`, then run `rollback-readback`. Preserve grants and keep binding contents out of evidence.
