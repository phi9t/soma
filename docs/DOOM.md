# Real Doom core qualification

The reference is pinned Doom core eab52d2fe5e58303696e129717553ec5bf031bb0
and modules f054be8fcdd2a0446eb8259d76dd4f6f76acc0b7, the same reference
revisions used by Insula Doom. Soma must not import a native Linux build,
native binaries, Vterm, libgccjit, or the full Insula Doom profile.

The first slice deliberately loads the actual doom-themes library and Doom
One theme into real GNU Emacs. This is **not** full Doom. The next acceptance
gate is a minimal real Doom profile: construct and freeze the pure-Elisp
package closure on a build machine, generate startup metadata at browser VFS
paths, and prove boot of the real core and selected modules without fetching
at runtime. Preserve native keys (no Evil), minimal completion (Vertico,
Orderless, Corfu if compatible), Python/Org, and Soma bridge; defer modules
requiring native executables or Emacs dynamic modules. Test the actual
early-init/init path rather than using a late load as proof of Doom boot.

