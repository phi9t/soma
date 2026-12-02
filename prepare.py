"""Assemble a static app from immutable versioned upstream inputs."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib, json, shutil, tarfile, urllib.request

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
DIST = ROOT / "dist"
WASMACS = "814bcfdc5e762039cdbb9820a4614db9ed2fd61e"
DOOM = "a59202912ad55014e53a685eee6cd94130bdd4fd"
PYODIDE = "314.0.8"
CDN = "https://cdn.jsdelivr.net/pyodide/v" + PYODIDE + "/full/"
CACHE.mkdir(exist_ok=True)

def get(url, dest, sha=None):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        tmp = dest.with_suffix(dest.suffix + ".partial")
        with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as w:
            shutil.copyfileobj(r, w)
        tmp.replace(dest)
    if sha and hashlib.sha256(dest.read_bytes()).hexdigest() != sha:
        raise ValueError(f"checksum mismatch: {dest}")
    return dest

def main():
    DIST.mkdir(exist_ok=True)
    upstream = CACHE / ("wasmacs-" + WASMACS)
    if not (upstream / "docs/app/xterm-atomics-pdump.html").exists():
        archive = get("https://codeload.github.com/modeverv/wasmacs/tar.gz/" + WASMACS,
                      CACHE / ("wasmacs-" + WASMACS + ".tar.gz"))
        with tarfile.open(archive) as tar:
            tar.extractall(CACHE, filter="data")
    shutil.copytree(upstream / "docs", DIST / "wasmacs", dirs_exist_ok=True)
    shutil.copytree(ROOT / "web", DIST, dirs_exist_ok=True)
    py = DIST / "pyodide"
    lock = json.loads(get(CDN + "pyodide-lock.json", py / "pyodide-lock.json").read_text())
    # The public Pyodide distribution includes the JS loader, core and stdlib.
    names = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip"]
    jobs = [(CDN+n, py/n, None) for n in names]
    packages = lock["packages"]
    pending, seen = ["numpy"], set()
    while pending:
        name = pending.pop()
        if name in seen: continue
        seen.add(name)
        p = packages[name]
        pending.extend(p.get("depends", []))
        jobs.append((CDN+p["file_name"], py/p["file_name"], p["sha256"]))
    xterm = {
        "https://cdn.jsdelivr.net/npm/@xterm/xterm@5/css/xterm.css":
            "https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.css",
        "https://cdn.jsdelivr.net/npm/@xterm/xterm@5/lib/xterm.js":
            "https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.js",
        "https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0/lib/addon-fit.js":
            "https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.js",
    }
    editor = DIST / "wasmacs/app/xterm-atomics-pdump.html"
    html = editor.read_text()
    for old, new in xterm.items():
        name = new.rsplit("/",1)[1]
        jobs.append((new, DIST / "vendor" / name, None))
        html = html.replace(old, "../../vendor/" + name)
    # Our own offline worker and static host provide the COI contract.
    html = html.replace('<script src="../coi-serviceworker.js"></script>', '')
    editor.write_text(html)
    jobs.append(("https://cdn.jsdelivr.net/npm/plotly.js-dist-min@3.1.0/plotly.min.js",
                 DIST / "vendor/plotly.min.js", None))
    for file in ["doom-themes-base.el","doom-themes.el","themes/doom-one-theme.el","LICENSE"]:
        jobs.append(("https://raw.githubusercontent.com/doomemacs/themes/"+DOOM+"/"+file,
                    DIST/"doom"/Path(file).name, None))
    for pkg, version in [("@xterm/xterm","5.5.0"),("@xterm/addon-fit","0.10.0"),("plotly.js-dist-min","3.1.0")]:
        jobs.append(("https://cdn.jsdelivr.net/npm/"+pkg+"@"+version+"/LICENSE",
                     DIST/"vendor"/(pkg.rsplit("/",1)[-1]+".LICENSE"),None))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda j: get(*j), jobs))
    # Snapshot the exact produced asset bytes; wheel checksums come from the upstream lock.
    files = sorted(p for p in DIST.rglob("*") if p.is_file() and p.name!="assets.json")
    manifest = [{"path":p.relative_to(DIST).as_posix(),
                 "sha256":hashlib.sha256(p.read_bytes()).hexdigest(),
                 "bytes":p.stat().st_size} for p in files]
    (DIST/"assets.json").write_text(json.dumps(manifest,separators=(",",":")))
    print(f"Prepared {len(manifest)} files, {sum(p['bytes'] for p in manifest)/2**20:.1f} MiB")

if __name__ == "__main__": main()

