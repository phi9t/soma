"""Build the read-only Doom runtime mounted before the Wasmacs entry point."""
import json
import tarfile

CORE = "eab52d2fe5e58303696e129717553ec5bf031bb0"
CORE_SHA256 = "ca2efbbde46245640a70f37d365d25b0fd8ffc950026748266df7384565f9267"
LIBRARIES = ("doom", "doom-lib", "doom-profiles", "doom-modules", "doom-emacs",
             "lib/buffers", "lib/ui", "lib/text", "lib/files", "lib/themes")


def replace_expected(source, old, new, count=1):
    if source.count(old) != count:
        raise ValueError(f"Unrecognized Wasmacs boot code near {old!r}")
    return source.replace(old, new)


def prepare_doom(root, cache, dist, get):
    archive = get("https://codeload.github.com/doomemacs/core/tar.gz/" + CORE,
                  cache / f"doom-core-{CORE}.tar.gz", CORE_SHA256)
    files = {}
    with tarfile.open(archive) as tar:
        for name in [".doom", "LICENSE", "early-init.el",
                     *[f"lisp/{lib}.el" for lib in LIBRARIES]]:
            with tar.extractfile(f"core-{CORE}/{name}") as member:
                files["doom/" + name] = member.read().decode()
    files["doom/.local/etc/@/init.30.2.el"] = (root / "doom/profile.el").read_text()
    files["doom/modules/tools/soma/config.el"] = (root / "web/profile.el").read_text()
    for name in ("editor-bridge.el", "soma-eglot.el", "ty.el", "soma-org.el", "soma-debug.el"):
        files["doom/modules/tools/soma/" + name] = (root / "web" / name).read_text()
    for name in ("doom-themes-base.el", "doom-themes.el", "doom-one-theme.el"):
        files["themes/" + name] = (dist / "doom" / name).read_text()

    (dist / "doom/runtime.json").write_text(json.dumps(files, separators=(",", ":")))
    worker = dist / "wasmacs/app/src/emacs-atomics-pdump-worker.js"
    source = worker.read_text()
    source = replace_expected(source, "  installXtermTermShim(Module.FS);",
                              (root / "doom/mount.js").read_text() + "\n" +
                              (root / "doom/eglot-mailbox.js").read_text() + "\n" +
                              (root / "doom/editor-mailbox.js").read_text() + "\n  installXtermTermShim(Module.FS);")
    # Select $HOME explicitly: Wasmacs reports different login and real names.
    source = replace_expected(source, '"--quick", "--no-splash", "-nw", ...COMMON_EVALS',
                              '"--user=", "--init-directory=/soma/doom", "--no-site-file", "--no-splash", "-nw", ...COMMON_EVALS', 2)
    worker.write_text(source)
