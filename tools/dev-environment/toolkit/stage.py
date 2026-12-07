"""Stage the installed toolkit pin with the Stressfrei launcher correction."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

PIN = "889654e965d2848d9b3c025aed13b105387333e2"
RUNNER = "scripts/dev-runner.py"
PINNED = {
    "SKILL.md": ("e0ea73d73d4d17218cb378ed7c9cca085a7199f25e2fac234a281e4bfd61d462", 0o644),
    "references/install.md": ("91741a27ea2b5401255bf562345d8d8504402928948bf5750f3e62c4c2542840", 0o644),
    "references/toolchain.md": ("baf558726b972fbb0b18f2c230588195399a784936d944a860e735d8b0ab6eb0", 0o644),
    "scripts/dev.sh": ("787098bca7c41bf04dc37af55216f7ad583d2e20d19371ba7a9c3bfe3c66cd8f", 0o755),
    RUNNER: ("aaea631e492e6fda3fcd6ad30bb9908cf9cc1bf29ae79820c0f32b7d4e898489", 0o644),
    "scripts/install.py": ("dd4b65f2f0abe7af3dd03362f2091bd787306a634d0350d37ca8d6826435541a", 0o644),
    "scripts/run-in-tools.sh": ("0476b8a960a0b21d9eb7df3bd6c71710ee5e2918a02cfa9c07a0920c8e04dd39", 0o755),
}
CORRECTED_RUNNER = "d0f7a53342f4c406146d30566699b5278690e654b25879b4028486873c62bb66"
V4_RUNNER = "2f25ddbbb7a6ba8c908755a89d8eaa52c49e9130781af22f560187f63c64ef99"
V5_RUNNER = "237e4b48a7253e5d3e7bb3444c3930a9dadee0fa85985d8c591a9b81e6bbafb9"
V5_FOLLOWUP_RUNNER = "0efd9f4a5db11983eee5e97d418c5f78521edf9a97d27dd5bb19f8b82d4b72b3"
V5_WORKLOAD_RUNNER = "1d13c059ce0dca816752a362a9668e8a5687e934989fbe0225f6fa3bb4255808"
V5_CANONICAL_RUNNER = "f3b6b0f5b81c14c51965f370bfd24511d7a439b30e9d5e97ae89aedb6a1f825a"
V8_RUNNER = "746665d2b06ea543a8b95dfe63aa14d984c46fa271dc98fb720f291036b05c67"
REVIEW1_RUNNER = "d86a2f61355fc82f5612f23f2bf9f673a8557fa3d04fa16ed73339fa06651f6d"
REVIEW2_RUNNER = "8a8e75fef9470ae3d15e9b6b4e9a871ecd720fab0e31b576d0c831775560bd01"
FUNCTIONAL_RUNNER = "edcb399f3de57dbf6349bf18076398f982bc57bd3133bdda12c8f17a966e0c64"
CLONE_REVIEW_RUNNER = "de212a9fe53be19c0a943f8b43af2091c1457c37d14d202cba4ef2f63312dfaf"
CLONE_READINESS_RUNNER = "f5f342f7ef0cfcccd8d8d1479053e798ef3bcad9610349b77095bf9482c55692"
CLONE_RESTORE_RUNNER = "382f3606c60c1785896f3dbd8fc29324649eb7f8d61bde31bc764c6c8a0aa66c"
PHP83_STATE_RUNNER = "be5a791fc6d20715d857885090e885dd7fca9b36165c02e826acdb07f9332e3e"
PHP83_TOOLS_RUNNER = "4c6340eca4adfeb9749c08566f7ff8e0327dd9c552dbf4e0d5cd6b8b1b5969ba"
REVISION_SWITCH_RUNNER = "02bbbd0489c6bdc29b8a9faea82901c93a7e6312c3ab33f54ba90f4d2fe55215"
RETAINED_START_RUNNER = "9bd67217b8169b995f3fab48bea3ee2825fed2288ccd1c3841d27df1a1757017"
ISOLATED_LAUNCHER = "700963a8e14517d31569a01dbbd1eb3bb861906e172a9ef0f6d8bcd4aef53e9f"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def read_regular(path):
    require(path.is_file() and path.resolve() == path, f"expected canonical regular file: {path.name}")
    return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)


def manifest(root):
    require(root.is_dir() and root.resolve() == root, "expected canonical artifact directory")
    entries = []
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "artifact contains a symlink")
        if not path.is_dir():
            payload, mode = read_regular(path)
            entries.append(f"{mode:04o} {digest(payload)}  {path.relative_to(root)}\n")
    return digest("".join(entries).encode())


def verify_toolkit(root, *, corrected, isolated=True, v4=False, v5=False, v5_followup=False, v5_workload=False,
                   v5_canonical=False, v8=False, review1=False, review2=False, functional=False, clone_review=False,
                   clone_readiness=False, clone_restore=False, php83_state=False, php83_tools=False,
                   revision_switch=False, retained_start=False):
    expected = PINNED | ({RUNNER: (CORRECTED_RUNNER, 0o644)} if corrected else {})
    if v4:
        expected[RUNNER] = (V4_RUNNER, 0o644)
    if v5:
        expected[RUNNER] = (V5_RUNNER, 0o644)
    if v5_followup:
        expected[RUNNER] = (V5_FOLLOWUP_RUNNER, 0o644)
    if v5_workload:
        expected[RUNNER] = (V5_WORKLOAD_RUNNER, 0o644)
    if v5_canonical:
        expected[RUNNER] = (V5_CANONICAL_RUNNER, 0o644)
    if v8:
        expected[RUNNER] = (V8_RUNNER, 0o644)
    if review1:
        expected[RUNNER] = (REVIEW1_RUNNER, 0o644)
    if review2:
        expected[RUNNER] = (REVIEW2_RUNNER, 0o644)
    if functional:
        expected[RUNNER] = (FUNCTIONAL_RUNNER, 0o644)
    if clone_review:
        expected[RUNNER] = (CLONE_REVIEW_RUNNER, 0o644)
    if clone_readiness:
        expected[RUNNER] = (CLONE_READINESS_RUNNER, 0o644)
    if clone_restore:
        expected[RUNNER] = (CLONE_RESTORE_RUNNER, 0o644)
    if php83_state:
        expected[RUNNER] = (PHP83_STATE_RUNNER, 0o644)
    if php83_tools:
        expected[RUNNER] = (PHP83_TOOLS_RUNNER, 0o644)
    if revision_switch:
        expected[RUNNER] = (REVISION_SWITCH_RUNNER, 0o644)
    if retained_start:
        expected[RUNNER] = (RETAINED_START_RUNNER, 0o644)
    if corrected and isolated:
        expected["scripts/dev.sh"] = (ISOLATED_LAUNCHER, 0o755)
    for name, (sha, mode) in expected.items():
        payload, actual_mode = read_regular(root / name)
        require((digest(payload), actual_mode) == (sha, mode), f"toolkit file differs from pin: {name}")


def stage(source, destination, *, revision_switch=False, retained_start=False):
    verify_toolkit(source, corrected=False)
    require(not retained_start or revision_switch, "retained start requires the revision switch launcher")
    parent = destination.parent
    require(parent.resolve() == parent and parent.stat().st_uid == os.geteuid()
            and stat.S_IMODE(parent.stat().st_mode) == 0o700, "expected private staging parent")
    destination.mkdir(mode=0o700)
    for name in PINNED:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    verify_toolkit(destination, corrected=False)
    patches = ("buildx-context.patch", "buildx-v4.patch", "buildx-v5.patch", "buildx-v5-followup.patch",
                 "buildx-v5-workload-evidence.patch", "buildx-v5-canonical-tag.patch", "stressfrei-v8-tools.patch",
                 "python-helpers.patch", "stressfrei-review1-source.patch", "stressfrei-review2-source.patch",
                 "stressfrei-functional-start.patch", "stressfrei-review-cache.patch", "php83-state.patch", "php83-tools.patch")
    if revision_switch:
        patches += ("revision-switch.patch",)
    if retained_start:
        patches += ("retained-start.patch",)
    for name in patches:
        patch = Path(__file__).with_name(name).resolve()
        subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", patch],
                       cwd=destination, check=True, stdout=subprocess.DEVNULL)
    verify_toolkit(destination, corrected=True, php83_tools=True, revision_switch=revision_switch,
                   retained_start=retained_start)
    require({str(path.relative_to(destination)) for path in destination.rglob("*") if path.is_file()}
            == set(PINNED), "unexpected staged toolkit file")
    print(f"Toolkit {PIN} corrected manifest SHA-256 {manifest(destination)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--revision-switch", action="store_true")
    parser.add_argument("--retained-start", action="store_true")
    options = parser.parse_args()
    try:
        stage(options.source, options.destination, revision_switch=options.revision_switch,
              retained_start=options.retained_start)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Toolkit staging failed: {error}")
