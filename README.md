

# What is pgmodeler-builder

A set of Github actions for generating monthly
builds of pgModeler for both Linux, Windows, and MacOS.

## What is pgModeler?

An **open-source, multiplatform database modeler for PostgreSQL**.
This project aims to be a reference database design tool when it
comes to FOSS in the PostgreSQL ecosystem.

## What is released?

In the [releases section](https://github.com/ccamacho/pgmodeler-builder/releases)
there will be a monthly build including:

- A build tarball for MacOS, Windows and Linux compiled sources.
- An .AppImage for Linux.
- A .dmg file for ARM MacOS.
- A .exe installer for Windows.

The workflow builds two pgModeler versions each month:

- **v1.2.3** (latest stable) — built with qmake
- **v2.0.0-beta** (latest pre-release) — built with cmake

These are configured in the `matrix` sections of the
[Windows](https://github.com/ccamacho/pgmodeler-builder/blob/main/.github/workflows/builder.yml),
[Linux](https://github.com/ccamacho/pgmodeler-builder/blob/main/.github/workflows/builder.yml),
and
[MacOS](https://github.com/ccamacho/pgmodeler-builder/blob/main/.github/workflows/builder.yml)
jobs inside `builder.yml`.

For adding new versions or releases include the new ones in the
`matrix` list of all three build jobs and all three test jobs, and update
the package count checked by the `release` job.

## How the builds are tested

Each package is tested on a fresh runner, separate from the one that built
it, and a release is published only when every test passes. Pull requests
run the same builds and tests but never publish.

| Platform | Tested on | Packages |
| --- | --- | --- |
| Linux | Ubuntu 22.04 and 24.04 | AppImage and zip |
| Windows | Windows Server (`windows-latest`) | installer and zip |
| MacOS | macOS 15, ARM | .dmg and zip |

- [`ci/check_deps.py`](ci/check_deps.py) fails if a package needs a library
  that it does not ship.
- [`ci/smoke_test.py`](ci/smoke_test.py) starts `pgmodeler` and
  `pgmodeler-se`, exports every sample model to SQL, PNG and SVG, and runs
  an export, import and diff against a temporary PostgreSQL server.

Logs and screenshots are attached to each workflow run as `results-*`
artifacts. To test an extracted Linux build locally (needs `xvfb`,
`x11-utils` and the PostgreSQL server binaries):

```bash
xvfb-run -a python3 ci/smoke_test.py --bindir AppDir/usr/bin
```

The Windows and MacOS packages are not signed with a publisher certificate,
and the tests do not cover SmartScreen or Gatekeeper warnings.

## What is missing?

Several optimizations could be applied to the workflow to make
the builds smaller and optimize how it runs. Any feedback and
improvements are welcomed with PRs.

- Making sure only the required libs are included.
- Avoiding duplicated builds and packages in the releases assets.
- Including commit information when creating builds from a
  branch.

## Usage hints

### Linux

- Make the AppImage executable: `chmod +x pgModeler-*.AppImage`
- `pgmodeler-cli` is in the Linux build zip, under `AppDir/usr/bin`. Run
  `pgmodeler-cli --create-configs` once before first use. On a
  machine without a display run it with `QT_QPA_PLATFORM=offscreen`.

### MacOS

- Open the .dmg file and drag pgModeler to your Applications folder.
- If MacOS refuses to open it, remove the download quarantine:
  `xattr -dr com.apple.quarantine /Applications/pgModeler.app`

### Windows

- Run the `pgmodeler-windows-setup-*.exe` installer.

## Consider donating

If you use, like, and think pgModeler deserves 
financial contribution, go ahead and help it!.
For more details about additional features,
screenshots, and other useful information,
please, visit the [project's official website](https://pgmodeler.io).
