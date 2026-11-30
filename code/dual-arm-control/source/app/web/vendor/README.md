# Vendored browser dependencies

All runtime JavaScript is served from the local dashboard. Browsers do not need
access to a CDN, npm, GitHub, or another public server.

- `three/`: Three.js tag **r164**; selected build, OrbitControls, STLLoader,
  ColladaLoader, TGALoader, GLTFLoader and BufferGeometryUtils. Source:
  https://github.com/mrdoob/three.js/tree/r164. MIT license in `three/LICENSE`.
- `curdf/`: URDFLoader and URDFClasses from **v0.12.6**. Source:
  https://github.com/gkjohnson/urdf-loaders/tree/v0.12.6/javascript/src.
  Apache-2.0 license in `curdf/LICENSE`.

URDFLoader has a local patch adding GLB/GLTF loading and reporting unsupported mesh formats as errors. Embedded GLB textures use TextureLoader to respect the existing img-src blob: policy without requiring connect-src blob:. The main
page uses an import map; no Node.js runtime or frontend build step is required
on the competition VM. Optional local browser testing uses Playwright 1.58.0
in `.tools/browser-venv` and the existing system Google Chrome.
