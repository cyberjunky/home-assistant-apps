# Bundled front-end libraries

Served by the app itself under `static/vendor/`, so the page needs no internet access for its own UI and isn't blocked by browser tracking protection. Only the Mind map page loads them, when it is opened.

| Library | Version | Licence | Source |
|---------|---------|---------|--------|
| three.js | 0.128.0 | MIT (see `three/LICENSE`) | https://github.com/mrdoob/three.js / `three@0.128.0`: `build/three.min.js`, `examples/js/controls/OrbitControls.js` |

Files are unmodified copies from the npm package `three-0.128.0.tgz` (its sha512 matches the registry's `dist.integrity`).
