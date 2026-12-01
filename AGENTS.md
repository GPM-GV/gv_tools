# GV Tools project instructions

- Use the current `gv_tools` checkout as the package workspace.
- Build fresh release artifacts into `dist/` in the package workspace.
- For every new version, update `docs/conf.py`, rebuild the complete Sphinx HTML
  manual in `docs/_build/html`, verify the generated title contains the new
  version, and include the rebuilt HTML in the source archive.
- Before delivering a release, remove older wheel and source-archive versions from `dist` so it contains only the current version.
- Keep notebooks in `notebooks/`, examples in `examples/`, and generated HTML in `HTML/`.
- Do not recreate the removed `release`, `piers_gauge_tools`, or `process_piers_plus` trees.
