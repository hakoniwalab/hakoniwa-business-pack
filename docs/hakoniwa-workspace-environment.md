# Hakoniwa Workspace Environment

[日本語](hakoniwa-workspace-environment-ja.md)

## Purpose

Hakoniwa Foundation keeps reusable binaries, libraries, a shared Python virtual environment, Core configuration, and runtime state under `work/foundation/`.

The Hakoniwa Workspace Environment applies that Foundation only to an isolated child process. It does not modify the parent shell or system Python. This prevents stale `hakopy.pyd` files, persistent `PYTHONPATH` entries, and unrelated virtual environments from taking precedence over the selected Foundation.

## Standard user operation

The entry point is the same on every supported OS:

```bash
python tools/workspace.py enter
```

`enter` refreshes the required preparation before starting an isolated child shell:

- regenerate compatibility activation scripts;
- update the Python bootstrap `.pth` when the Foundation venv exists;
- build the latest workspace environment;
- start a child shell without user profiles;
- prefix its prompt with `(hako)`.

Example:

```text
(hako) tmori@TakashinoMBP hakoniwa-business-pack %
```

The `(hako)` marker means the current shell is inside the Hakoniwa Workspace Environment.

The child shell starts at the `hakoniwa-business-pack` checkout root containing
`tools/`, even when `HAKONIWA_WORK_DIR` selects a different artifact directory.
Run `enter` separately from commands intended for the child shell.

Leave it with the same command on every OS:

```bash
exit
```

The child shell terminates and control returns to the unchanged parent shell. No environment-restoration command is required.

`exit` does not delete checkouts or Foundation/Recipe build artifacts. Re-enter
with the same checkout and work directory to resume; leaving the shell alone
does not require a rebuild. Stop running Recipes using their own stop procedure
before exiting. Operations requiring a separate Python environment, such as
ROS 2, belong in the terminal specified by their procedure, not the Foundation venv.

The standard lifecycle is:

```text
enter -> Hakoniwa work -> exit
```

## Managed boundary

```text
work/foundation/
├── install/
│   ├── bin/
│   ├── lib/
│   ├── python/                  # shared Foundation venv
│   └── share/hakoniwa/python/  # Core hakopy
├── config/cpp_core_config.json
├── activate
└── Activate.ps1
```

The environment sets Foundation-owned Python, binary, library, configuration, and runtime paths. It intentionally does not inherit `PYTHONPATH` or `PYTHONHOME`.

## Run one command

CI, Recipe wrappers, AI agents, and other non-interactive callers use:

```bash
python tools/workspace.py run -- <command> [args...]
```

`run` also refreshes the preparation before starting the command with the same workspace contract.

Example:

```bash
python tools/workspace.py run -- python tools/foundation.py doctor \
  --recipe recipes/examples/drone-single-mujoco-threejs.yaml
```

To run a repository-relative command from another directory without relying on a
platform-specific shell, pass its directory explicitly:

```bash
python tools/workspace.py run --cwd ../component-repository -- python assets/check.py
```

When the command itself is an explicit relative path, `run` resolves it from
`--cwd` before execution. Bare names such as `python` continue to use `PATH`.

```bash
python tools/workspace.py run --cwd ../component-repository -- ./bin/check
```

## Validate Python bindings

After entering the workspace, validate the selected interpreter and module origins with:

```bash
python tools/workspace.py doctor
```

The check requires:

- `sys.executable` and `sys.prefix` under the Foundation venv;
- `hakopy`, `hakoniwa_pdu`, and `hakoniwa_pdu_endpoint` resolved from the Foundation workspace.

The Business Pack Foundation Python contract is CPython 3.12 or later (3.14 recommended). Before component
build/install, `tools/foundation.py` validates that identity and requires Core's
abi3 `hakopy` with a CPython 3.12 floor. Foundation `doctor` accepts that
artifact on CPython 3.12 or later; an explicit `soabi` Receipt still requires
an exact SOABI match. Missing compatibility metadata or an ABI mismatch is
`INCOMPATIBLE`, not an invitation to load an undeclared extension.

## Low-level compatibility operations

`prepare`, the POSIX activation script, and the PowerShell activation script remain available for compatibility and debugging, but they are not the standard user workflow.

```bash
python tools/workspace.py prepare
source work/foundation/activate
deactivate_hakoniwa
```

```powershell
. .\work\foundation\Activate.ps1
Exit-HakoniwaWorkspace
```

Normal users should use the OS-independent `enter` and `exit` lifecycle.

## Best-effort Workspace identity diagnostics

Explicitly check whether the current shell belongs to this repository's managed
Workspace with:

```bash
python tools/workspace_guard.py
```

The standalone check validates the Workspace marker, repository root, Foundation
paths, and Python isolation environment, and exits non-zero on a mismatch. Its
integration into `recipe.py` (`doctor`, `plan`, `configure`, and `launch`) and
`foundation.py` (`toolchain`, `doctor`, `plan`, and `build`) is advisory: it prints
a `WARNING` but lets the command continue so that bootstrap and recovery remain
possible.

This guard is not a complete enforcement boundary or a security mechanism. It can
be bypassed, for example by invoking an individual Recipe tool directly. It also
does not require Foundation Python or install artifacts to exist, which preserves
clean bootstrap. After a warning, rerun from the repository root with either:

```bash
python tools/workspace.py enter
python tools/workspace.py run -- <command>
```

## Core upgrades and the runtime directory

Hakoniwa Core keeps its shared memory and master lock in files under `work/foundation/runtime/mmap`. A Core with fail-stop master locks (hakoniwa-core-cpp#62, hako-cmd 1.1.0 or later) refuses files left by an older Core (a 4096-byte `flock.bin`) and stops every master start. Mixed Core versions on one runtime directory are unsupported.

The directory belongs to the Foundation, and the Foundation installs every Core component together, so the Workspace entry (`enter` / `run`) completes an upgrade:

- The directory carries a stamp of the Core that made it (`.hakoniwa-runtime.json`: the hako-cmd version and the shared memory layout). When the installed Core differs from the stamp, or there is no stamp and a legacy `flock.bin` is present, and no Launcher session of this Workspace is running, the old files are moved to `work/foundation/runtime/mmap-upgrade-<time>/` (kept as evidence, the newest three) and the directory is stamped again.
- While a Launcher session runs nothing is moved; the entry tells you to stop it and enter again.
- A lock left by an owner that died during a run (`hako-cmd check` reports ABORT) is a separate case: stop everything, then run `hako-cmd recover`.

## Ownership

| Layer | Responsibility |
| --- | --- |
| Component `hako.py install` | Install Python/native artifacts into the Foundation boundary |
| Foundation workspace | Own the shared venv, Core Python, configuration, runtime state, and Receipts |
| Workspace Environment | Remove ambient Python discovery and put the Foundation first in a child process |
| `doctor` / smoke | Verify the selected interpreter and actual module origins |
| Recipe / Launcher wrapper | Use `workspace.py run` or the same environment contract |

The goal is not an OS-specific activation procedure. It is a clear lifecycle: enter the selected Hakoniwa Foundation, work inside it, and discard the child shell with `exit`.

## Do not bypass the Recipe boundary

If Foundation `doctor`, `plan`, or `build` reports that the selected Recipe has
missing or invalid `foundation_requirements`, treat that result as a Recipe
validity stop condition. Do not continue by invoking sibling component
repositories' `tools/hako.py`, doctor, build, or install commands directly.

Component repositories are source inputs selected by the Recipe and
Foundation. Component-local `.hako`, venv, build, or install state is not
Foundation state or validation evidence unless the Recipe explicitly owns that
path.

A managed executable Recipe declares both:

```yaml
execution_environment:
  workspace:
    mode: managed

foundation_requirements:
  component-id:
    capabilities:
      required_capability: true
```

When a managed Recipe needs Foundation Python but no Foundation component, keep
the same boundary with an explicit empty component set:

```yaml
foundation_contract:
  mode: required
  reason: This Recipe uses Foundation Python for its Python-only workflow.

execution_environment:
  workspace:
    mode: managed
  hakoniwa:
    install_prefix: work/foundation/install

foundation_requirements: {}

runtime_dependencies:
  python:
    interpreter: work/foundation/install/python
    requirements: recipes/requirements/<recipe-id>.txt
```

This exception does not bypass Foundation: `doctor` checks its Python runtime and
`configure` initializes or validates that runtime before installing the Recipe
requirements. It schedules no component builds. Without both Python declarations,
an empty `foundation_requirements` remains invalid.

Only after the applicable declarations are valid should execution continue through
`enter -> Foundation -> Recipe operations -> stop -> exit`. The authoritative
generated state remains under the Business Pack `work/` directory.
