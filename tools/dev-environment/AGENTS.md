# Stressfrei PHP tools and synthetic Portal

Candidate `@CANDIDATE@` on `dev/portal-environment`. Run the launcher from `@CHECKOUT@` on the existing `devteam-stressfrei` binding. Shaw operates the staged local install and integrated journey in the native worker shell and hands the exact commit and evidence directly to Harrison for independent review.

## Portless PHP tools

```sh
@PROJECT@/dev/dev.sh update
@PROJECT@/dev/dev.sh test
@PROJECT@/dev/dev.sh check
```

`update` builds and activates the PHP 8.3 tools image through the bound launcher. `test` and `check-controls` use the tools container to verify PHP 8.3 capabilities, valid and invalid PHP syntax, and missing-tool detection. `check` lints the bound checkout's committed HEAD. It is expected to expose the inherited syntax failure at `libraries/icalcreator/iCalcreator.class.php`. Record its actual status and investigate any additional failures. The launcher mounts a private read-only source projection for each commit. It verifies a cached projection against that commit's filtered archive and rejects drift. Local edits and untracked files stay on the host. The instance credential file `libraries/twitter/twitter.config.php` is excluded from all source projections and lint selection. The private source cache is separate from disposable Portal state. These commands have no Portal or DB dependency and require no synthetic credentials or Portal state. The tools container joins only the internal `api` bridge and publishes no port. There is no standalone PHP product build. Use the launcher for all project toolchain commands.

## Optional synthetic Portal

Use only the disposable page fixture. The corrected Firefly topology uses a normal `default` ingress bridge and internal `api` and `db` bridges. Tools join `api`, MariaDB joins `db`, and the combined Portal web/API service joins all three. Portal alone publishes TCP `127.0.0.1:18083` in ingress mode to its own port 80. The bridge topology is no proof of outbound isolation. Existing Apache route, host-header, logging, mount and job protections remain in effect. The Portal and database require the candidate's synthetic state bind. Real archives, restored operational records, and real credentials are outside this workflow.

After staged publication and readback, Shaw runs the integrated journey from the installed checkout. These are its Portal steps:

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
python3 -B -E "$ops" fixture page
python3 -B -E "$ops" restore
python3 -B -E "$ops" verify-restore
python3 -B -E "$ops" activate
python3 -B -E "$ops" smoke
)
```

The operator checks all three live networks, requested and effective port bindings, the host listener, mounts, DB health, denied routes, non-loopback negatives, and bounded cross-network TCP/DNS controls. If `start` fails, run `synthetic-start-readback` once before scoped stop and teardown, even if the readback exits nonzero. Record the same-run requested `HostConfig.PortBindings` and effective `NetworkSettings.Ports` or their unavailability when no Portal container exists. If `isolation` fails, retain its same-run readback, stop the journey before arming, and clean up the owned fixture. Do not retry. The launcher routes fixture import and comparison to an ephemeral `portal-tools` container on the internal `db` bridge. It mounts the scoped synthetic credential files and reads only the generated fixture. Activation verifies safe settings before releasing the article route. The smoke requires the fixture article marker in the actual loopback response and confirms cron state stayed unchanged. Record only status and scoped evidence.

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

The integrated handoff uses the unchanged staged installer with the verified toolkit pin `889654e965d2848d9b3c025aed13b105387333e2`. It captures the exact before-state, verifies the render and rollback digests, and checks the installed launcher, scope and guide pointer. Preserve the existing grants and guard configuration. Keep binding contents out of the evidence.
