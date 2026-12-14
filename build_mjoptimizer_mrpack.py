#!/usr/bin/env python3
"""Build the MJ Optimizer pack: a Fabric FPS pack for MJLauncher (Android) and PC launchers.

    python build_mjoptimizer_mrpack.py --mc 1.21.11
    python build_mjoptimizer_mrpack.py --mc 1.21.11 --boost --zip

Needs internet and Python 3.8+, no extra packages.

Outputs
  MJ-Optimizer.mrpack          Modrinth pack. The launcher installs Fabric Loader and
                               downloads the mods itself when you import it.
  MJ-Optimizer-manual.zip      (--zip) mods + Fabric installer jar + README, for launchers
                               that cannot import .mrpack files.

Flags
  --boost    FPS boost preset: low render/simulation distance, minimal particles, no vsync.
             Use it on a NEW profile, because it ships an options.txt.
  --extras   Logical Zoom + Mod Menu.
  --c2me     C2ME (faster chunk loading, more CPU/RAM).

Optional: a folder named "overrides" next to this script (options.txt, config/...) is
bundled into the .mrpack. Your own overrides/options.txt wins over the boost preset.
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

API = "https://api.modrinth.com/v2"
FABRIC_META = "https://meta.fabricmc.net/v2/versions"
UA = {"User-Agent": "mj-optimizer-pack-builder/1.1 (personal modpack script)"}

# Modrinth project slugs
CORE = [
    "fabric-api", "sodium", "lithium", "ferrite-core", "modernfix",
    "immediatelyfast", "entityculling", "moreculling", "cull-leaves",
    "badoptimizations", "ebe", "dynamic-fps", "memoryleakfix", "noisium",
    "sodium-extra", "reeses-sodium-options",
]
EXTRAS = ["logical-zoom", "modmenu"]
HEAVY = ["c2me-fabric"]
MUST_HAVE = {"fabric-api", "sodium"}

BOOST_OPTIONS = """renderDistance:6
simulationDistance:5
entityDistanceScaling:0.5
particles:2
biomeBlendRadius:0
mipmapLevels:1
enableVsync:false
maxFps:260
"""


def get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode({k: json.dumps(v) for k, v in params.items()})
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code != 429 and e.code < 500:
                raise
        except urllib.error.URLError:
            pass
        time.sleep(2 * (attempt + 1))
    sys.exit("Could not reach " + url + " - check your internet connection.")


def download(url):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 * (attempt + 1))
    sys.exit("Could not download " + url)


def newest(versions):
    """Newest release; falls back to newest beta, then alpha."""
    for kind in ("release", "beta", "alpha"):
        for v in versions or []:
            if v["version_type"] == kind:
                return v
    return None


def side(value):
    return value if value in ("required", "optional", "unsupported") else "optional"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mc", default="1.21.11", help="Minecraft version, must match your launcher (default 1.21.11)")
    ap.add_argument("--boost", action="store_true", help="FPS boost preset (ships an options.txt)")
    ap.add_argument("--zip", action="store_true", help="also build a manual-install zip with the Fabric installer")
    ap.add_argument("--extras", action="store_true", help="also add Logical Zoom + Mod Menu")
    ap.add_argument("--c2me", action="store_true", help="also add C2ME (faster chunk loading, more CPU/RAM)")
    ap.add_argument("--out", default="MJ-Optimizer.mrpack")
    a = ap.parse_args()
    loader = "fabric"

    queue = CORE + (EXTRAS if a.extras else []) + (HEAVY if a.c2me else [])
    seen, chosen, skipped, notes = set(), {}, [], []

    while queue:
        ref = queue.pop(0)
        if ref in seen:
            continue
        seen.add(ref)
        proj = get(f"{API}/project/{ref}")
        if not proj:
            skipped.append((ref, "not found on Modrinth"))
            continue
        if proj["id"] in chosen:
            continue
        versions = get(f"{API}/project/{proj['id']}/version",
                       {"loaders": [loader], "game_versions": [a.mc]})
        ver = newest(versions)
        if not ver:
            skipped.append((proj["title"], f"no Fabric build for {a.mc} yet"))
            continue
        if ver["version_type"] != "release":
            notes.append(f"{proj['title']}: only a {ver['version_type']} build exists ({ver['version_number']})")
        chosen[proj["id"]] = (proj, ver)
        for d in ver.get("dependencies", []):
            if d["dependency_type"] == "required" and d.get("project_id"):
                queue.append(d["project_id"])

    slugs = {p["slug"] for p, _ in chosen.values()}
    if not MUST_HAVE <= slugs:
        sys.exit(f"Fabric API or Sodium has no Fabric build for {a.mc} yet. Try another --mc.")

    clashes = {d["project_id"] for _, v in chosen.values() for d in v.get("dependencies", [])
               if d["dependency_type"] == "incompatible"} & set(chosen)
    for pid in clashes:
        notes.append(f"WARNING: {chosen[pid][0]['title']} is flagged incompatible with another included mod")

    loaders = get(f"{FABRIC_META}/loader")
    fabric_loader = next(x["version"] for x in loaders if x.get("stable"))

    files = []
    for proj, ver in chosen.values():
        f = next((x for x in ver["files"] if x.get("primary")), ver["files"][0])
        files.append({
            "path": "mods/" + f["filename"],
            "hashes": {"sha1": f["hashes"]["sha1"], "sha512": f["hashes"]["sha512"]},
            "env": {"client": side(proj["client_side"]), "server": side(proj["server_side"])},
            "downloads": [f["url"]],
            "fileSize": f["size"],
        })
    files.sort(key=lambda x: x["path"].lower())

    index = {
        "formatVersion": 1,
        "game": "minecraft",
        "versionId": "1.0.0",
        "name": "MJ Optimizer Boost" if a.boost else "MJ Optimizer",
        "summary": "High-FPS Fabric pack for MJLauncher: Sodium, Lithium, culling and memory fixes.",
        "files": files,
        "dependencies": {"minecraft": a.mc, "fabric-loader": fabric_loader},
    }

    # --- .mrpack -------------------------------------------------------------
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("modrinth.index.json", json.dumps(index, indent=2))
        have = set()
        if os.path.isdir("overrides"):
            for root, _, names in os.walk("overrides"):
                for n in names:
                    p = os.path.join(root, n).replace(os.sep, "/")
                    z.write(p, p)
                    have.add(p)
        if a.boost and "overrides/options.txt" not in have:
            z.writestr("overrides/options.txt", BOOST_OPTIONS)

    # --- manual zip (mods + Fabric installer) --------------------------------
    zip_path = None
    if a.zip:
        zip_path = os.path.splitext(a.out)[0] + "-manual.zip"
        installers = get(f"{FABRIC_META}/installer")
        inst = next(x for x in installers if x.get("stable"))
        inst_name = f"fabric-installer-{inst['version']}.jar"
        readme = (
            f"MJ Optimizer - manual install\n"
            f"Minecraft {a.mc}, Fabric Loader {fabric_loader}\n\n"
            f"1. Launch vanilla Minecraft {a.mc} once from your launcher, then close it.\n"
            f"2. Run {inst_name} (use your launcher's option for running a .jar, or double-click on PC).\n"
            f"   Pick Minecraft {a.mc}, Loader {fabric_loader}, and your launcher's game folder.\n"
            f"3. Copy the jars from this zip's mods/ folder into the game folder's mods/ folder.\n"
            f"4. Select the new Fabric profile in your launcher and start it.\n"
        )
        if a.boost:
            readme += "5. Boost preset: copy options.txt into the game folder (new profiles only).\n"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                data = download(f["downloads"][0])
                if hashlib.sha1(data).hexdigest() != f["hashes"]["sha1"]:
                    sys.exit("Checksum mismatch for " + f["path"])
                z.writestr(f["path"], data)
            z.writestr(inst_name, download(inst["url"]))
            if a.boost:
                z.writestr("options.txt", BOOST_OPTIONS)
            z.writestr("README.txt", readme)

    print(f"\nBuilt {a.out}: Minecraft {a.mc}, Fabric Loader {fabric_loader}, {len(files)} mods"
          + (" (boost preset)" if a.boost else ""))
    if zip_path:
        print(f"Built {zip_path} (mods + Fabric installer + README)")
    for p in sorted(f["path"][5:] for f in files):
        print("  +", p)
    for name, why in skipped:
        print(f"  - skipped {name}: {why}")
    for n in notes:
        print("  !", n)


if __name__ == "__main__":
    main()
