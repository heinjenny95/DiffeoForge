# DiffeoForge website

Run the following command at the repository root with Python 3.11 or later.

```sh
python website/build.py website/_dist
```

Open `website/_dist/index.html` in a browser. Use a new destination for each
build. The result is a static site with relative paths, suitable for a project
subdirectory on GitHub Pages. The command publishes nothing and requires no
backend or network access. The installer remains disabled until v1.0.0.

## Repository build

The five workflow tabs use the screenshots from the
[synthetic example](../docs/PUBLIC_REFERENCE_WALKTHROUGH.md). They open at full
size. The site links to the reference walkthrough and the desktop guide.

## Interactive tutorial build

The worked example has its own data bundle. It supplies the meshes and their
landmarks before and after alignment, the paired surfaces, atlas scores,
reconstructions, principal component animations and tutorial downloads.
Keep the bundle and generated site outside the repository. The rendered page
and scripts expose these data to anyone who can read the site.

```sh
python website/build.py ../local-preview --example ../example-bundle
```

Only use a trusted bundle. It contains HTML and executable browser assets.
`example.json` supplies the example-specific fields in the HTML templates,
a `tutorial_sha256` for `tutorial-body.html` and a `files` mapping from names
in `assets/` to SHA-256 digests. The build checks that the referenced media
match the manifest. These checks cover file integrity, not permission to
distribute the data.

The 3D views use the original triangle connectivity and share a camera
between the visible layers of each comparison. The page reads saved
results offline. It does not fit an atlas or run PCA.

## Verification

Run `python -m pytest tests/test_website_build.py`. Check the interactive
build in a browser with both mouse and touch. Test the specimen selectors,
alignment switch, independent layer visibility, rotation, reset, full screen,
linked atlas points, heatmap playback and tutorial downloads.

The fonts and icons have separate licences under [static/assets](static/assets).
