"""Assemble a static app from immutable versioned upstream inputs."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib, json, shutil, tarfile, tempfile, urllib.request
from prepare_emacs import prepare_emacs
from prepare_doom import prepare_doom
from prepare_ty import prepare_ty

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
    # Key download reuse by immutable URL, including the runtime version.
    # Building from an empty directory prevents deleted assets leaking into Pages.
    cached = CACHE / "downloads" / hashlib.sha256(url.encode()).hexdigest()
    if sha and dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() != sha:
        dest.unlink()
    if not dest.exists():
        if sha and cached.exists() and hashlib.sha256(cached.read_bytes()).hexdigest() != sha:
            cached.unlink()
        if not cached.exists():
            cached.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cached.parent, delete=False) as stream:
                tmp = Path(stream.name)
            try:
                with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as stream:
                    shutil.copyfileobj(response, stream)
                if sha and hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
                    raise ValueError(f"checksum mismatch: {url}")
                tmp.replace(cached)
            finally:
                tmp.unlink(missing_ok=True)
        shutil.copyfile(cached, dest)
    if sha and hashlib.sha256(dest.read_bytes()).hexdigest() != sha:
        raise ValueError(f"checksum mismatch: {dest}")
    return dest

def build(dist):
    dist.mkdir()
    upstream = CACHE / ("wasmacs-" + WASMACS)
    if not (upstream / "docs/app/xterm-atomics-pdump.html").exists():
        archive = get("https://codeload.github.com/modeverv/wasmacs/tar.gz/" + WASMACS,
                      CACHE / ("wasmacs-" + WASMACS + ".tar.gz"))
        with tarfile.open(archive) as tar:
            tar.extractall(CACHE, filter="data")
    prepare_emacs(upstream / "docs", dist / "wasmacs", WASMACS)
    shutil.copytree(ROOT / "web", dist, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    py = dist / "pyodide"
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
    editor = dist / "wasmacs/app/xterm-atomics-pdump.html"
    html = editor.read_text()
    for old, new in xterm.items():
        name = new.rsplit("/",1)[1]
        jobs.append((new, dist / "vendor" / name, None))
        html = html.replace(old, "../../vendor/" + name)
    # Our own offline worker and static host provide the COI contract.
    html = html.replace('<script src="../coi-serviceworker.js"></script>', '')
    editor.write_text(html)
    jobs.append(("https://cdn.jsdelivr.net/npm/plotly.js-dist-min@3.1.0/plotly.min.js",
                 dist / "vendor/plotly.min.js", None))
    for file in ["doom-themes-base.el","doom-themes.el","themes/doom-one-theme.el","LICENSE"]:
        jobs.append(("https://raw.githubusercontent.com/doomemacs/themes/"+DOOM+"/"+file,
                    dist/"doom"/Path(file).name, None))
    for pkg, version in [("@xterm/xterm","5.5.0"),("@xterm/addon-fit","0.10.0"),("plotly.js-dist-min","3.1.0")]:
        jobs.append(("https://cdn.jsdelivr.net/npm/"+pkg+"@"+version+"/LICENSE",
                     dist/"vendor"/(pkg.rsplit("/",1)[-1]+".LICENSE"),None))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda j: get(*j), jobs))
    prepare_doom(ROOT, CACHE, dist, get)
    prepare_ty(ROOT, dist)
    # Snapshot the exact produced asset bytes; wheel checksums come from the upstream lock.
    files = sorted(p for p in dist.rglob("*") if p.is_file() and p.name!="assets.json")
    manifest = [{"path":p.relative_to(dist).as_posix(),
                 "sha256":hashlib.sha256(p.read_bytes()).hexdigest(),
                 "bytes":p.stat().st_size} for p in files]
    (dist/"assets.json").write_text(json.dumps(manifest,separators=(",",":")))
    print(f"Prepared {len(manifest)} files, {sum(p['bytes'] for p in manifest)/2**20:.1f} MiB")

def main():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".soma-build-") as work:
        stage = Path(work) / "dist"
        build(stage)
        # Only publish a complete build. Restore the previous tree if moving
        # the finished directory into place fails.
        backup = Path(work) / "previous"
        if DIST.exists():
            DIST.rename(backup)
        try:
            stage.rename(DIST)
        except OSError:
            if backup.exists():
                backup.rename(DIST)
            raise


if __name__ == "__main__":
    main()
