"""Recreate a post trial from its published shader diff, or build its state-reading sibling."""

import argparse
import difflib
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from build import HERE, SR, digest, tree
from clips import require
from repeat_delta import shader_diff

sys.path.insert(0, str(SR / "tests/resolve"))
import check

BASE = "6a5cd43495ab05d4247796b3e8b9974bd27db1cb"
LEDGER = "895c6a4b4f0fbf245c8df92749f56fa01b21a5b1"
ALLOWED = ("jsr_acc.frag", "jsr_acc_half.frag", "jsr_decide.frag", "post_weights.glsl")
ENABLED = {**check.POST_VARIANTS, "jsr_decide.frag": ("jsr_decide.frag", ())}
DISABLED = {
    **check.ACC_VARIANTS,
    "jsr_acc.frag": ("jsr_acc.frag", ()),
    "jsr_acc_half.frag": ("jsr_acc_half.frag", ()),
}


def normalize(record):
    r = dict(record)
    require(r["revision"] == BASE, "unrecognized post baseline")
    # The single half-pass experiment predates the multi-shader record.
    if isinstance(r["shader"], str):
        r["shader"] = {"jsr_post_half.frag": r["shader"]}
        r["source"] = {"jsr_acc_half.frag": r["source"]}
        r["flags"] = {"jsr_post_half.frag": r["flags"]}
        r["ordinary_spirv"] = {"jsr_acc_half.frag": r["ordinary_spirv"]}
    names = set(r["source"])
    require(
        names and names <= set(ALLOWED) and ("post_weights.glsl" not in names or "jsr_acc.frag" in names),
        "unexpected post sources",
    )
    flags = {ident: list(defines) for ident, (src, defines) in ENABLED.items() if src in names}
    require(flags and r["flags"] == flags and r["shader"].keys() == flags.keys(), "post shader coverage")
    off = {ident for ident, (src, _) in DISABLED.items() if src in names}
    require(r["ordinary_spirv"].keys() == off, "ordinary shader coverage")
    headers = {ident.replace(".", "_") + ".h" for ident in flags}
    require(r["inputs"].keys() == names | headers, "input coverage")
    for field in ("ordinary_spirv", "inputs", "shader", "source"):
        for h in r[field].values():
            require(
                isinstance(h, str) and len(h) == 64 and all(x in "0123456789abcdef" for x in h),
                "invalid SHA-256 digest",
            )
    return r


def unpack(root, ledger):
    names = [
        "compositor",
        "temporal_bench/chain_replay.c",
        "temporal_bench/build_chain.sh",
        "npu_sr/zsr_npu_proto.h",
    ]
    if ledger:
        names.append("layer/jitter_shm.h")
    else:
        # The same sources also build the optional arm64 replay. Include
        # its driver selector, with no shared objects or vendor binaries.
        names.extend(["temporal_bench/live_replay.h", "app/gpu/driver.c", "app/gpu/driver_name.h"])
    # Use public Neuron+ history. The evidence retains the original experiment
    # IDs. Restore its exact replay sources with the reviewed differences.
    if ledger:
        ref = "6d4ac3bdf45484bc7fa271d1bbc63073cf6cd5d8"
        patch = HERE / "baselines/ledger.patch"
        checksum = "f3189d508e6db229a79c5d28ec207a4a97d680f881dc62c99400b23f682771ee"
    else:
        ref = "f9773845c1f44a293678e6b2ff6de46ce62cb287"
        patch = HERE / "baselines/base.patch"
        checksum = "be3e822d1c43fd35db6dd8c5551256d7521b059b80da42ef8403be2526888bac"
    delta = patch.read_bytes()
    require(hashlib.sha256(delta).hexdigest() == checksum, "changed replay baseline")
    archive = subprocess.check_output(
        ["git", "-C", SR.parents[2], "archive", ref + ":integration/droiddeck-dev/zerosr", *names]
    )
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as src:
        for member in src:
            p = Path(member.name)
            require(
                (member.isdir() or member.isfile()) and not p.is_absolute() and ".." not in p.parts,
                "unexpected archived entry",
            )
            if member.isfile():
                (root / p).parent.mkdir(parents=True, exist_ok=True)
                (root / p).write_bytes(src.extractfile(member).read())

    # These two compatibility patches were never part of the measured trees.
    for version in ("0525a46", "2943af0"):
        (root / "compositor" / f"droiddeck-{version}-jitter-sr.patch").unlink()
    subprocess.run(["patch", "-p1", "--batch", "--fuzz=0", "--no-backup-if-mismatch"],
                   cwd=root, input=delta, check=True, stdout=subprocess.PIPE)


def patch_sources(root, manifest, diff):
    folder = root / "compositor"
    originals = {k: (folder / k).read_bytes() for k in manifest["source"]}
    for k, data in originals.items():
        require(hashlib.sha256(data).hexdigest() == manifest["source"][k], "changed baseline " + k)
    # Allow just canonical unified text diffs for named fragment inputs. Never
    # interpret modes, renames, file creation or user-supplied paths.
    parts = diff.splitlines(keepends=True)
    pos = 0
    rebuilt = []
    for k in ALLOWED:
        if k not in originals:
            continue
        start = pos
        names = ["a/compositor/" + k, "b/compositor/" + k]
        require(
            parts[pos : pos + 2]
            == [("--- " + names[0] + "\n").encode(), ("+++ " + names[1] + "\n").encode()],
            "unexpected post patch target",
        )
        pos += 2
        while pos < len(parts) and not parts[pos].startswith(b"--- "):
            require(parts[pos].startswith((b"@@ ", b"+", b"-", b" ")), "unexpected patch metadata")
            pos += 1
        updated = subprocess.check_output(
            ["patch", "-s", "--force", "--fuzz=0", "--output=-", folder / k],
            input=b"".join(parts[start:pos]),
        )
        require(hashlib.sha256(updated).hexdigest() == manifest["inputs"][k], "changed patched file " + k)
        rebuilt.extend(
            difflib.diff_bytes(
                difflib.unified_diff,
                originals[k].splitlines(True),
                updated.splitlines(True),
                names[0].encode(),
                names[1].encode(),
            )
        )
        (folder / k).write_bytes(updated)
    require(pos == len(parts) and b"".join(rebuilt) == diff, "noncanonical post patch")


def reconstruct(index, tools, dest, ledger=False, *, control=False):
    require(not (ledger and control), "choose one replay layout")
    require(index["source"] == BASE[:8], "unknown source")
    manifest = normalize(index["override"])
    diff = shader_diff(index)
    tools = tools.resolve(strict=True)
    require(not dest.exists() and not dest.is_symlink(), "choose a fresh output directory")
    dest = dest.resolve()
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging:
        tmp = Path(staging)
        root = tmp / "source"
        unpack(root, ledger)
        if ledger:
            # The CPU Vulkan study allows the first shader compilation on a
            # loaded host to finish. Keep the qualified RTX worker untouched.
            replay = root / "temporal_bench/chain_replay.c"
            source = replay.read_text()
            wait = "vkWaitForFences(g_dev, 1, &fence, VK_TRUE, 5000000000ull)"
            require(source.count(wait) == 2, "changed host fence policy")
            replay.write_text(source.replace(wait, wait.replace("5000000000ull", "60000000000ull")))
        folder = root / "compositor"

        def shader(ident, variants):
            name, flags = variants[ident]
            out = tmp / (ident + ".spv")
            subprocess.run(
                [tools / "glslc", "-O", *["-D" + k + "=1" for k in flags], name, "-o", out],
                check=True,
                cwd=folder,
            )
            subprocess.run([tools / "spirv-val", "--target-env", "vulkan1.0", out], check=True)
            return out

        for ident, h in manifest["ordinary_spirv"].items():
            require(digest(shader(ident, DISABLED)) == h, "changed original program " + ident)
        if control:
            for k, h in manifest["source"].items():
                require(digest(folder / k) == h, "changed control " + k)
            require(
                index["peer"] == "f2226497a5555ae464fcbd4e88e685bd0ba4f2d6d8734bb1fc1be0b1f8464719",
                "unrecognized control",
            )
            result = {
                "revision": BASE,
                "headers": tree(folder, "*.h"),
                "worker": index["peer"],
                "patch": None,
            }
            root.rename(dest)
            return result
        patch_sources(root, manifest, diff)
        for ident, h in manifest["ordinary_spirv"].items():
            require(digest(shader(ident, DISABLED)) == h, "changed disabled program " + ident)
        for ident, h in manifest["shader"].items():
            spv = shader(ident, ENABLED)
            require(digest(spv) == h, "changed post program " + ident)
            (folder / (ident.replace(".", "_") + ".h")).write_text(check.header(ident, spv.read_bytes()))
        for name, h in manifest["inputs"].items():
            require(digest(folder / name) == h, "changed post input " + name)
        receipt = {
            "revision": LEDGER if ledger else BASE,
            "patch": manifest["patch"],
            "headers": tree(folder, "*.h"),
            "worker": None if ledger else index["fixed"],
        }
        root.rename(dest)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("tools", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ledger", action="store_true", help="use the instrumentable replay revision")
    parser.add_argument("--control", action="store_true", help="extract the original RW2 control")
    args = parser.parse_args()
    print(
        json.dumps(
            reconstruct(
                json.loads(args.index.read_bytes()),
                args.tools,
                args.output,
                args.ledger,
                control=args.control,
            )
        )
    )
