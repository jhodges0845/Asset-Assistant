# Contributing to Asset Assistant

Thank you for helping improve Asset Assistant. The project is an artist-first, open-source Blender add-on with a Python core.

## Before starting

- Read [README.md](README.md), [docs/roadmap.md](docs/roadmap.md), and [LICENSE](LICENSE).
- Check existing issues and pull requests to avoid duplicate work.
- For significant changes, open an issue to discuss scope and acceptance criteria before implementing.
- Be respectful of artists' edits: avoid destructive changes to existing assets and saved work.

## Find the code

- Start with [object_core/objects.py](object_core/objects.py) for the provider registry.
  Keep geometry, rigging and animation logic independent of Blender.
- Start with [blender_adapter/__init__.py](blender_adapter/__init__.py) for add-on
  setup. Workspace renderers are composed before Blender registers the UI.
  Add paired feature hooks in `_features()` so teardown follows reverse order.
- Follow [workflow_ui.py](blender_adapter/workflow_ui.py) for workspace layout
  and [presentation_registry.py](blender_adapter/presentation_registry.py)
  for renderer ownership and ordering. Preserve explicit preview, apply and cancel.
- For Human-specific work, see the [code map](docs/human-workflow.md#reading-the-code).

## Build and test

Run these commands from the repository root. The core suite uses standard Python.
CI runs it on Python 3.9 through 3.12.

```sh
python -m unittest discover -s tests/core -v
python -m scripts.build_blender_addon
```

The builder writes `dist/asset_assistant.zip`. Edit the source packages and
rebuild after changes. Keep generated archives and review scenes out of commits.

For Blender changes, use **Blender 5.2.1**. Follow the [integration test steps](docs/blender.md#test)
and [isolated package check](docs/blender.md#check-the-release-zip).
The [CI workflow](.github/workflows/tests.yml) lists the save/reopen, LOD and
installer checks. Include focused regression tests and document any skipped checks.

For visual changes, include screenshots or playback evidence when feasible.
For export changes, identify the destination app and version you tested.
Keep [manual acceptance](docs/alpha-acceptance.md) separate from automated results.
Update the affected guides and roadmap when behavior or scope changes.

## Pull requests

- Make small, reviewable changes with a clear problem statement.
- Explain user-visible effects, compatibility implications, tests run, and any tests not run.
- Link related issues and attach screenshots or recordings when visual behavior changes.
- Do not submit secrets, personal data, copyrighted third-party assets without permission, or generated artifacts that are not needed for review.

## Licensing

Contributions submitted for inclusion are expected to be compatible with the repository's **GPL-3.0-or-later** license. By contributing, you represent that you have the rights needed to submit your work under that license. Copyright remains with its respective holders unless separately agreed in writing.

## Security reports

Please follow [SECURITY.md](SECURITY.md) for suspected vulnerabilities rather than posting exploitable details in a public issue.

## Community

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
