# Browser Doom profile

Soma runs GNU Emacs 30.2 with Doom core 2.2.4 pinned to
`eab52d2fe5e58303696e129717553ec5bf031bb0`. During assembly,
`prepare_doom.py` checks the core archive checksum and packs the upstream
early-init file, Doom's Lisp libraries, the theme, and Soma's single module
into `doom/runtime.json`. This asset travels with the static site and its
offline cache.

The Wasmacs worker mounts these files under `/soma` before calling Emacs.
The empty `--user=` switch selects the current home directory in GNU startup.
The Wasm build reports a synthetic login alongside an unknown real username,
which otherwise makes Emacs search an unresolved named home. The
`--init-directory=/soma/doom` switch then selects Doom's real early-init.
Doom initializes its frozen profile, runs its normal TTY startup, and loads
the `:tools soma` module through its startup hook. The module lives in
`web/profile.el`, where the native Python-mode bindings and editor bridge
are defined. User files live separately in `/home/user`.

The profile omits the interactive package manager and Evil. Its working
closure is pure Emacs Lisp plus the libraries already in the Emacs runtime.
Changes to the module set, core version, or themes go through the static
build. Inspect the running profile with `M-:` and the following expression:

```elisp
(list (doom-version) (featurep 'doom-emacs) (doom-profile-p doom-profile)
      (modulep! :tools soma) (key-binding (kbd "C-f"))
      (bound-and-true-p evil-local-mode) custom-enabled-themes)
;; => ("2.2.4" t t t forward-char nil (doom-one))
```
