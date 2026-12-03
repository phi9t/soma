# Experimental ty browser engine

This is the genuine Astral ty WebAssembly engine from the upstream ty playground,
at Ruff revision 15b50ae000c4c666d6a8a6129706ed3074c5f965. The MIT license
is included. The compressed WASM is unmodified after decompression. The small
JS module isolates the generated wasm-bindgen bindings from the pinned published
bundle, exports Workspace/Position/Range/PositionEncoding/version/init and changes
the fallback asset URL to a local relative path. It contains no playground
UI, telemetry, or sharing service. The source URLs and hashes are in lock.json.

The upstream npm package publication is not yet released (astral-sh/ty#4338).
This is a pinned experimental binary integration, not an independently reproduced
Rust build. For a maintained release, build the exact upstream crate via its
pinned Rust toolchain and wasm-pack, target web, then replace both matching
generated artifacts together after running the acceptance tests. Do not scrape
or dynamically import the upstream playground at runtime.
