"""Verify the pinned experimental ty engine, and mirror the executing NumPy API."""
import gzip
import hashlib
import json
import shutil
import zipfile

def prepare_ty(root, dist):
    vendor = root / "third_party" / "ty"
    lock = json.loads((vendor / "lock.json").read_text())
    out = dist / "ty"
    out.mkdir()
    for name, sha in lock["artifacts"].items():
        path = vendor / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("ty artifact checksum mismatch: " + name)
        shutil.copyfile(path, out / name)
    if hashlib.sha256(gzip.decompress((out / "ty_wasm_bg.wasm.pack").read_bytes())).hexdigest() != lock["wasm_sha256"]:
        raise ValueError("ty WASM checksum mismatch")
    for name in ("LICENSE", "README.md", "lock.json"):
        shutil.copyfile(vendor / name, out / name)
    wheel, = (dist / "pyodide").glob("numpy-*.whl")
    with zipfile.ZipFile(wheel) as z:
        sources = {name: z.read(name).decode("utf8") for name in z.namelist()
                   if name.startswith("numpy/") and name.endswith((".py", ".pyi", "/py.typed"))
                   and not set(name.split("/")) & {"tests", "test", "f2py"}}
    payload = json.dumps(sources, ensure_ascii=False, separators=(",", ":")).encode()
    (out / "numpy-sources.json.pack").write_bytes(gzip.compress(payload, compresslevel=6, mtime=0))
