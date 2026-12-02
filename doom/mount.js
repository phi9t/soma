  // Install application-owned files outside the persisted home directory.
  // The upstream early-init.el must be visible before Emacs parses its argv.
  const doomResponse = await fetch(new URL("../../../doom/runtime.json", self.location.href));
  if (!doomResponse.ok) throw new Error(`Doom runtime: HTTP ${doomResponse.status}`);
  const doomFiles = await doomResponse.json();
  for (const [relative, content] of Object.entries(doomFiles)) {
    const path = "/soma/" + relative;
    Module.FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
    Module.FS.writeFile(path, content);
  }
