# Hakoniwa Product Recipes

Recipes describe how a user goal can be realized with Hakoniwa components.
Catalog entries are the parts list. A Recipe is the system design that composes
those parts into an implementable Demo or product path.

## Definition

A Hakoniwa Recipe is a structured system-composition document:

- It starts from a user goal.
- It selects components from `catalog/`.
- It assigns each component a role.
- It describes PDU, Endpoint, asset, artifact, and time-model relationships.
- It states feasibility and missing pieces.
- It separates design feasibility from runtime validation.
- It records component-to-component connection contracts.
- It separates runtime physics artifacts from visualization artifacts.
- It gives a minimal Demo path that can validate the design.
- It records the Agency Boundary when a step requires human judgement, physical
  action, external permission, credentials, license entitlement, or explicit
  real-world approval.

The first goal is not code generation. The first goal is to convert an ambiguous
user request into a Hakoniwa-valid system composition.

Before writing executable topology or runbook steps, read:

- `../docs/hakoniwa-runtime-primer.md`
- `../docs/hakoniwa-agent-human-boundary.md`

The Runtime Primer explains executable Hakoniwa runtime assumptions. The Agent /
Human Boundary explains who may perform each step and where execution must stop
for human or external involvement.

## Recipe Reasoning Flow

Use this order:

```text
Capability
  -> Feasibility
  -> Validation
  -> Agency Boundary
  -> Execution
```

These are separate dimensions.

- **Capability** asks what each component can do.
- **Feasibility** asks whether the selected components form a credible system.
- **Validation** records what has actually been executed or verified.
- **Agency Boundary** records what the agent may execute and where a human or
  external authority is required.

In particular:

```text
feasible != agent_can_execute
verified != safe_to_execute_without_human
```

A technically feasible Recipe may still be blocked by a human decision, physical
action, permission, license entitlement, credential, cost approval, or real-world
safety boundary.

## Using Existing Recipes

When an AI or human receives a user request, do not stop at the Catalog search.
After candidate components are found, check `recipes/examples/*.yaml` for an
existing composition that already covers the goal or a close variant.

Listing Recipe filenames is not enough. Open and read the matching Recipe before
executing a Demo from a component README.

Use the existing Recipe to recover:

- validated and unvalidated paths;
- target and execution environment assumptions;
- required launchers, commands, and runtime artifacts;
- connection contracts;
- automation choices such as scripted controllers instead of manual devices;
- observability criteria and known failure signals;
- Agency Boundary gates, when present.

Prefer adapting an existing Recipe over rediscovering execution steps from source
repositories.

- [Athrill ARM926EJ-S build](examples/athrill-arm926-build.yaml) builds the emulator of the EV3's processor board from five pinned sources on macOS or Linux and runs a one-line program on it. Your own ELF or kernel image starts with the installed boot tool.
- [Athrill ESP32-C3 build](examples/athrill-esp32c3-build.yaml) builds and installs the RISC-V emulator from four pinned sibling checkouts and checks the UART0 self-test. The JIT runs on macOS and Linux. Windows uses the interpreter.
- [Athrill ESP32-S3 build](examples/athrill-esp32s3-build.yaml) builds and installs the Xtensa emulator from four pinned sibling checkouts and checks the output of both cores on macOS, Linux, or Windows. The JIT runs on macOS and Linux.
- [Athrill RH850/F1x build](examples/athrill-rh850-build.yaml) builds the CAN-enabled athrill3 executable from four pinned sources on macOS or Linux.
- [Two RH850 ECUs and a Raspberry Pi 4 on one CAN bus](examples/athrill-rh850-two-ecus-can.yaml) compares two runs of the three machines in one Athrill process and optionally shows the ROS 2 nodes with rqt_graph. [日本語ガイド](../docs/athrill-two-ecus-can-guide-ja.md)
- [Athrill Pixhawk 4 PX4 with the Gazebo x500 in process, QGroundControl and a browser view](examples/athrill-pixhawk-px4-gazebo-x500-viewer.yaml) runs the stock PX4 ELF with gz-sim 10 inside the Athrill process (not PX4 SITL), flown from QGroundControl at real time and drawn in the browser. `start --udp` adds PX4 Hawkeye as a second viewer (the firmware's MAVLink estimate next to the physics truth in the browser). [日本語ガイド](../docs/athrill-px4-gazebo-guide-ja.md)
- [Athrill Pixhawk 4 PX4 with the Hakoniwa Drone x500 in process, QGroundControl and a browser view](examples/athrill-pixhawk-px4-hakoniwa-x500-viewer.yaml) is the same flight with the other physics: Hakoniwa Drone v5.2.0's x500 (MuJoCo, non-commercial license) inside the Athrill process, flown from QGroundControl and drawn in the browser. `start --udp` adds PX4 Hawkeye as a second viewer (the firmware's MAVLink estimate next to the physics truth in the browser). [日本語ガイド](../docs/athrill-px4-hakoniwa-guide-ja.md)
- [Athrill Pixhawk 4 PX4 with in-process Hakoniwa x500 and Hawkeye on native Windows](examples/athrill-pixhawk-px4-hakoniwa-x500-hawkeye.yaml) no longer runs, because the Windows binaries of Hakoniwa Drone were withdrawn; on macOS, Linux and WSL2 use `start --udp` of the two Recipes above. [日本語ガイド](../docs/athrill-px4-hawkeye-guide-ja.md)

## Generate The Human-Facing Recipe Guide

### Public Robot Arm reference

[`nova5-public-reference`](examples/nova5-public-reference.yaml) links to the
public `teras-project/hakoniwa-robot-arm` quick start and environment-specific
procedures. It is discovery metadata, not a Business Pack-owned launchable Demo.
Use the external Nova5 Recipe for the full Foundation requirements and follow its
setup, build, operation and shutdown sequence. Generic `configure` of the
reference alone does not build the simulator or ROS workspace.
That external Nova5 Recipe follows its own repository's format, not this
Business Pack Recipe schema, so `validate_recipes.rb` does not apply to it.

### Per-step execution context

Commands in `demo.prerequisites` and `demo.steps` may declare an optional
`execution_context`. The guide shows these preconditions beside the individual
Copy button:

```yaml
execution_context:
  location: container
  terminal: docker-ros-bridge
  cwd: /workspace/hakoniwa-robot-arm
  environment: ROS workspace activated; Foundation venv must not be active
  shell_transition: false
```

`location`, `terminal`, `cwd` and `environment` are required non-empty strings
when the mapping is present; `location` is `host` or `container`.
`shell_transition` is an optional boolean, defaulting to `false`.
Unknown fields and malformed values are rejected by the Recipe validator and
guide generator.

Describe where the command **starts**. For an interactive container attachment,
use `location: host`, a separate normal Host terminal role, its Host checkout
directory, and `shell_transition: true`. Put the subsequent Container command
in a separate step, with its Container directory and ROS environment. The guide
warns the user to confirm the new prompt before continuing. Use the same rule
for entering or leaving a managed child shell.

The generated Workspace enter/exit cards still apply to the Host `host-hako`
terminal. Unannotated commands retain their existing Workspace assumptions;
Container roles must use separate terminals, not that Host Foundation shell.
The metadata does not change directories, activate environments, execute or
validate the command, or prove that its success condition has been met.
Continue to declare observable success conditions with `expected`.

Explicitly contextual commands are displayed verbatim, including `python3`
or `/usr/bin/python3`; they are not rewritten to Workspace `python`.
Repeated contextual commands remain separate steps, even in the same terminal,
because an intervening operation may have changed the shell or runtime state. Recipes
without this optional metadata retain their previous rendering and command
normalization.

### Generating a guide

The common user entry point is a generated workspace guide. Pass any Recipe YAML
to the generic guide command:

```bash
python3 tools/recipe.py guide --recipe recipes/examples/<recipe-id>.yaml
```

This always writes:

```text
work/recipes/<recipe-id>/index.html
```

Use `--open` to open it in the default browser. Guide generation is read-only
with respect to the declared Recipe operations: it does not execute `configure`,
`build`, `start`, or cleanup commands. The page projects the Recipe goal,
components, feasibility, validation, current Foundation inspection, declared
Demo commands, Agency Boundary, artifacts, and missing pieces into a human-facing
workflow.

Foundation may be `MISSING`, `INCOMPATIBLE`, or `UNKNOWN`; this does not block
guide generation. The generated page is the handoff point. Follow its commands
to prepare Foundation and run the Recipe-specific workflow.

Before executing those commands, use the generic Recipe doctor when the Recipe
declares versioned local requirements:

```bash
python3 tools/recipe.py doctor --recipe path/to/<recipe-id>.yaml
```

The doctor is read-only. It checks both Foundation and
`recipe_local_requirements`, including environment-variable path overrides and
required files, directories, or executables. Use the unified plan to inspect
missing sibling repositories, Foundation build actions, and Recipe Python
packages, then configure them through the same user-facing entry point:

```bash
python3 tools/recipe.py plan --recipe path/to/<recipe-id>.yaml
python3 tools/recipe.py configure --recipe path/to/<recipe-id>.yaml
```

`configure` clones only missing dependencies into declared sibling paths, calls
the internal Foundation plan/build engine, and installs declared Recipe Python
requirements into Foundation Python. It never overwrites an existing directory
and never clones into a missing path selected through an override environment
variable. Direct `foundation.py` commands remain available for component and CI
maintenance, but Recipe users need only `recipe.py`. The contract is defined in
[`recipes/schema.yaml`](schema.yaml).

Git dependencies may declare `source.submodules` to restrict initialization
to named paths. An empty list skips submodule initialization for that dependency.
Omitting it uses recursive initialization.

### Building A Recipe Dependency (version 2)

A Recipe-specific native component (not a Foundation component) is built and
installed through its own `tools/hako.py` when the Recipe declares
`recipe_local_requirements_schema_version: 2` and gives the dependency a
`build`. Version 1 Recipes are read exactly as before.

```yaml
recipe_local_requirements_schema_version: 2
recipe_local_requirements:
  hakoniwa-sensor-pro:
    root: {default_path: ../hakoniwa-sensor-pro, override_env: HAKO_SENSOR_PRO_ROOT, relative_to: recipe_repository}
    source: {type: git, url: https://github.com/hakoniwalab/hakoniwa-sensor-pro.git, revision: <pinned revision>}
    build:
      contract: hako_cli                 # call the component's tools/hako.py
      config: config/build/urban-car.yaml  # optional, relative to the dependency root
      operations: [configure, build, install]  # optional; build and install are required
    required_artifacts:
      - {path: tools/hako.py, kind: file}                     # phase source (default)
      - {path: lib/libhakoniwa_sensor.a, kind: file, phase: installed}
```

```bash
python tools/recipe.py plan --recipe path/to/<recipe-id>.yaml       # shows the build; asks only for source files
python tools/recipe.py configure --recipe path/to/<recipe-id>.yaml  # ... then hako.py configure
python tools/recipe.py build --recipe path/to/<recipe-id>.yaml      # hako.py build
python tools/recipe.py install --recipe path/to/<recipe-id>.yaml    # hako.py install, receipt, doctor
```

| Rule | Why |
|---|---|
| Business Pack runs `<Foundation Python> tools/hako.py <operation> [--config <file>] --build-dir work/recipes/<id>/build/<dependency> --install-dir work/recipes/<id>/install` in the dependency root | One flow for every component; the component owns what the build does |
| The install prefix is the Recipe workspace's `install/`, never the component's own tree or a system directory | Each Recipe keeps its own generated files |
| Dependencies run in declaration order and share the install prefix (`HAKONIWA_RECIPE_INSTALL`); `HAKONIWA_FOUNDATION_INSTALL` names the Foundation prefix | A later component can use what an earlier one installed |
| `plan` asks only for what the source has (`phase: source`, plus `tools/hako.py`) | Built files do not exist before the build |
| `doctor` asks for `phase: installed` artifacts under the install prefix and for the receipt `recipe.py install` writes (`share/hakoniwa/recipe-receipts/<dependency>.json`); files placed by hand are not enough | The install is known to come from this flow |
| `doctor` warns when the checkout moved after the install | A stale build is visible |
| `configure` ends with a doctor that skips installed artifacts | They come after `build` and `install` |
| `${RECIPE_INSTALL}` is available in `recipe_runtime.environment` | A launcher can find installed files |

Use `build.recipe_config` for a manifest in the Recipe repository in place of
`build.config`. Recipe JSON manifests expand runtime placeholders such as
`${DEPENDENCY:hakoniwa-core-pro}` and are written under the dependency build
directory. A whole JSON string `${ENV:NAME:-default}` reads a user input.
An empty default yields JSON `null`. Keep those inputs consistent through
configure, build and install.

A dependency with `build.requires_installed` names earlier v2 builds it needs
in the shared prefix before configure. `recipe.py build` installs those
prerequisites after building them, then configures and builds the dependent
component. A dependency with `enabled_if_env` is included when the variable
has a value.

A source delivery without git information marks its root with an empty
`.hakoniwa-repository-root` file; `recipe.py` takes the directory holding it as
the Recipe repository. A delivery tool that filters files by extension must
write the marker after filtering. The design is
[`docs/recipe-local-component-build-ja.md`](../docs/recipe-local-component-build-ja.md).

When a Recipe declares `recipe_runtime_schema_version: 1`, `configure` also
materializes a resolved runtime contract:

```text
work/recipes/<recipe-id>/
├── environment.json
├── activate
├── Activate.ps1
└── config/launcher.json
```

Start its generated Launcher directly through the Recipe entry point:

```bash
python tools/recipe.py launch --recipe path/to/<recipe-id>.yaml
```

`launch` composes the Workspace and Recipe environments internally, so the
Launcher terminal does not need to source `activate`. Additional operator or
client terminals first run `workspace.py enter`, then source the generated
Recipe activation when they require the same resolved runtime paths. Secrets,
tokens, passwords, credentials, and API keys must not be persisted in this
runtime contract.

`recipe_runtime.workflow.prepare_launch` receives a new `${RECIPE_SESSION}`
directory for run-specific inputs. `session_environment` adds values for
preparation and the Launcher. Use `launcher.prepend_path` and
`launcher.prepend_lib_path` when the Launcher process itself needs a
Recipe-installed command or library. On POSIX the foreground CLI becomes the
Launcher and receives terminal interrupts and signals at the same PID.
An unset `launcher.enabled_if_env` variable reports the demo as unavailable.

Cross-platform native Recipes may use `${NATIVE_BIN_PREFIX}`,
`${NATIVE_EXECUTABLE_SUFFIX}` and `${NATIVE_SHARED_LIBRARY_SUFFIX}` in declared
local artifact paths and Recipe runtime environment values. They resolve to
`mac`/empty/`.dylib`, `linux`/empty/`.so`, or `win`/`.exe`/`.dll` for macOS,
Linux (including WSL2), and Windows respectively.
Recipe-specific `configure` implementations may enrich the same `index.html`
with resolved paths and generated resources while preserving it as the common
handoff surface. Recipe-specific executables live under
[`tools/recipe/`](../tools/recipe/README.md); repository-wide Foundation,
Catalog, and workspace management remains under the top-level `tools/`.

The generated guide uses the same OS-independent Workspace lifecycle for every
Foundation-aware Recipe:

```text
python tools/workspace.py enter
        ↓
(hako) Foundation and Recipe operations
        ↓
Recipe stop
        ↓
exit
```

Commands shown between `enter` and `exit` use `python tools/...` and do not
expose the absolute Foundation Python path. `exit` restores the parent shell; it
does not terminate Launcher-managed background processes. A running Recipe must
execute its declared `stop` operation first. CI and other non-interactive
callers may use `python tools/workspace.py run -- <command>`.

If Foundation `doctor`, `plan`, or `build` rejects the selected Recipe because
`foundation_requirements` is missing or invalid, stop and treat that result as
a Recipe authoring or migration gap. Do not continue by invoking sibling
components' local doctor, build, or install commands. Their standalone output
does not establish the selected Foundation or composed Recipe state.

An executable Recipe that declares `execution_environment.workspace.mode:
managed` must also declare a non-empty `foundation_requirements` mapping. A
legacy or architecture-only Recipe may omit both until it is intentionally
migrated to the managed Workspace contract.

Migrated Recipes also declare their classification explicitly:

```yaml
foundation_contract:
  mode: required
  reason: This Recipe executes Core shared memory and hakopy.
```

or, for setup/package Recipes that do not execute Core, SHM, `hako-cmd`, or
`hakopy`:

```yaml
foundation_contract:
  mode: not_required
  reason: This Recipe only verifies and extracts a binary package.
```

`required` must be paired with managed Workspace execution and non-empty
`foundation_requirements`. `not_required` must not declare either. The reason
is part of the machine-readable review boundary; it is not a generic escape
hatch for legacy Recipes.

A Recipe that imports `hakopy` must require
`hakoniwa-core-pro.capabilities.python_binding: true`. Business Pack Foundation
then uses the Core stable-ABI build with a CPython 3.12 floor, requires
the Core Receipt to report `binding_mode: abi3` and `abi_floor: "3.12"`, and
accepts that artifact from CPython 3.12 or any later 3.x Foundation interpreter.
An explicit `soabi` Receipt still requires an exact SOABI match. A system
Python, an undeclared compatibility copy, or an import from another venv is not
compatible evidence.

## QEMU RX Plant And TurtleBot3

The [QEMU RX Recipe](examples/qemu-rx-hakoniwa.yaml) targets Apple silicon
macOS and x86-64 Linux, including Ubuntu 24.04 on WSL2. Its platform-specific
host packages are listed in the Recipe. The QEMU fork builds and installs the
only Core used at runtime. MuJoCo Robots configures after that Core is
available and builds its pinned Endpoint against it. MuJoCo configure may
download the pinned SDK. QEMU configure may download pinned QEMU subprojects
and Core dependencies.

Prepare RX GCC explicitly and export `RX_GCC` as the absolute path to
`rx-elf-gcc`, or put that command on PATH. With `RX_TOOLCHAIN` unset the
plant remains available and line trace is reported as unavailable.

The QEMU fork documents its [explicit toolchain setup and locked Cargo fetch](https://github.com/hakoniwalab/hakoniwa-qemu/blob/1123a648b239a66e6ee9782b5087cff001cc1335/README.md#building-with-toolshakopy).
From its checkout, Linux users run `python3.12 tools/hako.py toolchain fetch
--build-dir "$PWD/build/toolchains"` for RX Rust. Supply RX GCC separately.
To build GNU RX GCC, run `python3.12 tools/hako.py toolchain build --build-dir
"$PWD/build/toolchains" --rx-rust-root ../rx-rust`. On macOS that command also
builds RX Rust from source and can take hours. Prepare the Rust submodules and
host packages listed in the QEMU fork's README first. For line trace, export
`RX_TOOLCHAIN` as the absolute toolchain directory before Recipe configure.
After configure, run the component's locked Cargo fetch with `BUILD_DIR` set
to the absolute Recipe `build/hakoniwa-qemu` directory. Then build and install.

```bash
recipe=recipes/examples/qemu-rx-hakoniwa.yaml
python3.12 tools/recipe.py plan --recipe "$recipe"
python3.12 tools/recipe.py configure --recipe "$recipe"
# With RX_TOOLCHAIN set, do the QEMU component's locked Cargo fetch here.
python3.12 tools/recipe.py build --recipe "$recipe"
python3.12 tools/recipe.py install --recipe "$recipe"

work_root="${HAKONIWA_WORK_DIR:-work}"
recipe_work="$work_root/recipes/qemu-rx-hakoniwa"
"$work_root/foundation/install/python/bin/python" "${HAKO_QEMU_EXAMPLE_SOURCE:-../hakoniwa-qemu}/tools/hako.py" smoke determinism \
  --config "$recipe_work/build/hakoniwa-qemu/qemu-rx-hakoniwa.json" \
  --build-dir "$recipe_work/build/hakoniwa-qemu" --install-dir "$recipe_work/install"

# With RX_TOOLCHAIN set, stop the headless run with Ctrl+C after a lap.
HAKO_TB3_DISABLE_VIEWER=1 python3.12 tools/recipe.py launch --recipe "$recipe"
python3.12 recipes/config/qemu-rx-runtime.py verify --latest
```

The optional plant Launcher template also uses installed binaries. To use it
directly with the stock Launcher, activate the Recipe environment, prepend
`$HAKO_PREFIX/bin` to PATH, choose an absolute `QEMU_RUN` directory and set
`HAKO_CONFIG_PATH="$QEMU_RUN/cpp_core_config.json"`. Run `python3.12
recipes/config/qemu-rx-runtime.py prepare-determinism "$QEMU_RUN"` before
passing `recipes/launcher/qemu-rx-determinism.json` to the Launcher. The
component's `smoke determinism` is the five-run reference check.

## Target Environment Requirement

A Recipe can describe a platform-neutral composition, but an executable Demo or
runbook must define a target environment.

Before producing executable steps, collect or state:

- OS and version;
- CPU architecture;
- native, container, VM, or WSL execution mode;
- required runtimes such as Godot, MuJoCo, Python, Node.js, Docker, or .NET;
- Python 3.12 or later (3.14 recommended) for Hakoniwa Python workflows;
- Hakoniwa install prefix; Foundation-aware Recipes use
  `work/foundation/install`, while legacy Recipes may still state a system
  prefix such as `/usr/local/hakoniwa`;
- whether required components are already built;
- commercial/private component availability;
- required physical devices;
- permissions and credentials that affect execution.

If missing information changes commands, feasibility, or Agency Boundary, ask the
user before writing the runbook.

For Foundation-aware Recipes that use Hakoniwa shared memory, PDU, Python
controllers, or the launcher, declare `foundation_requirements` and use:

```bash
python3 tools/recipe.py doctor --recipe <recipe.yaml>
python3 tools/recipe.py plan --recipe <recipe.yaml>
python3 tools/recipe.py configure --recipe <recipe.yaml>
```

The Recipe doctor delegates to the read-only Foundation inspection and also
checks versioned Recipe-local dependencies. `plan` remains read-only;
`configure` delegates component build/install to Foundation and prepares other
declared environment dependencies. Keep ports, processes, producers, browser
state, and user gates in the Recipe runtime preflight. Direct `foundation.py`
commands are for Foundation/component maintenance. `bash tools/doctor.bash`
remains available to Recipes that explicitly use the legacy system install.

## Recipe-Specific Python Dependencies

Foundation-aware Python Recipes use the shared interpreter under
`work/foundation/install/python`. Keep two ownership classes distinct:

- Foundation component packages are installed by the owning component's
  `hako.py` flow and are represented by Component Receipts.
- Recipe-specific packages, such as a gamepad library used only by one Demo, are
  pinned in a Recipe-owned requirements file and installed idempotently by that
  Recipe's `configure` operation.

Record the relationship explicitly:

```yaml
runtime_dependencies:
  python:
    interpreter: work/foundation/install/python
    requirements: recipes/requirements/<recipe-id>.txt
    packages:
      - name: example-package
        version: 1.2.3
        purpose: Describe why this Recipe needs it.
```

The Recipe doctor should import the package through the exact Foundation
interpreter. Do not use a successful install into system Python, Blender Python,
pyenv, Homebrew, or another venv as readiness evidence.

### MuJoCo

A Recipe whose C++ programs build against MuJoCo names the version file and what it is for:

```yaml
runtime_dependencies:
  mujoco:
    version_file: ../hakoniwa-mujoco-robots/MUJOCO_VERSION.txt
    purposes: [physics]   # physics: headers and libmujoco; camera: also libmujoco_filament
```

`configure` then puts the release, once per version and checked by SHA-256, into
`work/foundation/mujoco/mujoco-<version>/` (`tools/mujoco_sdk.py`). A repository looks there for
the version in its own `MUJOCO_VERSION.txt` and downloads by itself only outside a Workspace.
A new version is added to `catalog/mujoco-releases.json` first.
[Repositories that depend on MuJoCo, and how to raise the version](../docs/mujoco-dependent-repo-tree-ja.md)
(Japanese) lists the order and the checks.

Python tools need only `mujoco-core==<version>` (simulation, `mujoco.Renderer`, viewer). Before
installing the requirements, `configure` removes a MuJoCo package of another version or name:
`mujoco` 3.x and `mujoco-core` write the same folder, and one over the other breaks the import.

A managed Recipe that uses Foundation Python but no Foundation component may
declare an explicit empty component set. This exception is valid only when both
the Foundation interpreter and a Recipe-owned requirements file are declared:

```yaml
foundation_contract:
  mode: required
  reason: This Recipe uses Foundation Python for its Python-only workflow.

foundation_requirements: {}

runtime_dependencies:
  python:
    interpreter: work/foundation/install/python
    requirements: recipes/requirements/<recipe-id>.txt
```

For this shape, `recipe.py doctor` verifies Foundation Python, `plan` contains no
component build actions, and `configure` initializes or validates Foundation
Python before installing the Recipe requirements. An omitted interpreter,
requirements file, or explicit empty mapping is not a Python-only Foundation
declaration.

Because the Foundation venv is shared, do not silently change a pinned package
when two Recipes require incompatible versions. Report the conflict and define a
new environment/profile policy before changing the common Foundation contract.

## Feasibility, Validation, And Connection Contracts

`feasibility` describes whether the Catalog supports a credible system design. It
does not mean the Recipe has been executed.

`validation` describes what has actually been run or checked:

- `not_tested`
- `partially_verified`
- `verified`
- `blocked`

Component capability and composition confidence are separate. Two components may
both be capable while the connection between them still requires an adapter,
runtime contract, world-composition step, generated artifact, or environment
assumption.

Each important `connections[]` entry should therefore include a `contract` with:

- `status`
- `requires`
- `validation_notes`

## Prerequisite Recipes

Component-specific, platform-specific setup that is reusable across multiple
Demos belongs in its own Recipe. A consuming Recipe should reference that base
Recipe through:

- a `depends-on-<recipe-id>` constraint;
- a validation step whose evidence points to the prerequisite Recipe;
- a Demo prerequisite step that checks the prepared Artifacts without repeating
  the setup commands.

For example,
[`hakoniwa-drone-core-mujoco-mac-setup.yaml`](examples/hakoniwa-drone-core-mujoco-mac-setup.yaml)
owns macOS Drone binary acquisition, repository-local MuJoCo installation,
Mach-O link adjustment, and `otool` verification. The Drone Three.js Recipe
owns only its Foundation requirements, runtime configuration, launch, mission,
and visual validation.

## Agency Boundary

`agency_boundary` is currently optional so existing Recipes remain valid. Add it
for new executable Recipes when human involvement, real hardware, external
permissions, consequential decisions, or license/credential gates exist.

The section has four parts:

```yaml
agency_boundary:
  agent_actions: []
  human_decisions: []
  human_actions: []
  required_permissions: []
```

### `agent_actions`

Use for steps the agent may execute autonomously inside the approved software or
simulation scope.

```yaml
agent_actions:
  - id: run_simulation
    description: Launch and validate the simulation-only composition.
    autonomous: true
    preconditions:
      - user_requested_execution
```

Typical examples include generating configuration, building approved components,
running simulation-only processes, inspecting logs, and cleaning up known local
processes.

### `human_decisions`

Use when the agent may recommend but a person must make the final judgement.

```yaml
human_decisions:
  - id: approve_model_fidelity
    description: Decide whether the selected model fidelity is sufficient.
    required_before:
      - customer_acceptance
```

Typical examples include accepting physical-model fidelity, choosing evaluation
criteria, accepting partially verified behavior, selecting a licensing path, or
approving a change in project scope, cost, or deliverables.

### `human_actions`

Use when a person must perform a physical or externally situated action.

```yaml
human_actions:
  - id: connect_flight_controller
    description: Physically connect the flight controller over USB.
    confirmation_required: true
    required_before:
      - hardware_in_the_loop_test
```

Typical examples include wiring hardware, powering devices, placing fixtures,
physical calibration, real-world measurements, or onsite procedures.

A later automated step must not assume the action occurred until the human confirms
it or reliable evidence proves completion.

### `required_permissions`

Use when execution depends on an external authority, credential, entitlement, or
explicit approval.

```yaml
required_permissions:
  - id: commercial_license
    description: Confirm entitlement to the required commercial component.
    status: required
    required_before:
      - commercial_component_execution
```

Typical examples include private-repository access, commercial licenses, API keys,
VPN access, managed-machine install rights, deployment/publish/purchase approval,
or approval before connecting simulation output to real hardware.

## Human Gates

A human gate is part of the Recipe topology, not an operational footnote.

When a step has `required_before`, all dependent execution steps must stop until
the gate is satisfied.

Examples:

```text
Generate motor command in simulation
  -> agent may execute

Send motor command to real actuator
  -> explicit approval gate
```

```text
Launch browser viewer
  -> agent may execute

Press Connect in browser
  -> human action gate

Run mission and claim visual verification
  -> only after connection is confirmed
```

Do not silently cross from simulation to real-world actuation.

## Executable Recipe Side Effects And Cleanup

Executable Recipes must describe side effects and cleanup. Starting a simulator,
bridge, viewer, HTTP server, or background process is part of the Demo contract.

For each long-running asset, record:

- whether it is started by a launcher or manually;
- whether it opens a GUI, browser, socket, shared-memory segment, or service;
- the readiness or success signal;
- how it is stopped;
- process names or PIDs to check if execution is interrupted.

Do not run fetch, build, install, launch, deployment, or server commands only to
answer a capability question. First identify or draft the Recipe, then execute it
when the user asks and the Agency Boundary permits it.

Avoid broad cleanup such as killing every Python process. Stop known launcher
sessions and recorded PIDs only.

## Blocked Or Unknown Recipes

A Recipe may document a blocked investigation, but it must not look runnable when
a runtime path is unknown.

If a simulator, service, launcher asset, component identity, permission, or human
gate is unresolved:

- do not use `feasibility.status: feasible` unless the technical path is actually credible;
- do not use `validation.status: verified` without execution evidence;
- do not invent component IDs;
- do not use runnable-looking placeholder commands;
- put technical unknowns in `missing_pieces`;
- put human/external gates in `agency_boundary`;
- mark dependent execution as blocked until the gate is satisfied.

Search hits are not evidence.

## Artifact Sets

Do not assume a robot model has one universal artifact path. Group artifacts by
consumer intent:

- `physics_artifacts`
- `visualization_artifacts`
- `pdu_artifacts`
- `runtime_artifacts`

State validation separately for each set. Successful GLB generation does not prove
an MJCF is runtime-ready, and a successful MuJoCo run does not prove the Godot or
Foxglove path is verified.

## Demo Observability

A Demo is useful only if intended behavior is visible or measurable. State:

- observable success signals;
- failure signals;
- world or fixture requirements;
- automatic controllers or scripted inputs;
- launcher readiness behavior;
- lifecycle evidence separately from behavioral evidence.

For sensor Recipes, the world must exercise the sensor. A LiDAR Demo needs relevant
obstacles; a camera Demo needs visible geometry and lighting; a contact Demo needs
an object along the motion path.

Launcher startup or exit alone is not proof that the intended behavior occurred.

If observability requires human action, model it as an explicit gate.

### Background Launcher Readiness And Operator Handoff

For a background Launcher Recipe, keep these states separate:

```text
Launcher session RUNNING != Demo Ready
```

The session state proves that the lifecycle control surface is available. Demo
readiness must be declared from the behavior the Recipe needs, for example:

- simulator log reaches `WAIT RUNNING`;
- a native Viewer reports that its window/thread started;
- HTTP and WebSocket ports accept connections;
- a Bridge accepts its downstream connection;
- expected PDU or visual-state data changes.

When useful, record these conditions under `demo.readiness`. Treat a fixed
startup delay as an implementation note, not as the success signal. A
background `start` step must also hand control back to the operator explicitly:
state that the Demo continues running, identify what to observe, and print the
viewer, status, and stop commands plus session/log locations.

## Multi-Process Mirror Pattern

For multi-robot Hakoniwa Demos, one useful pattern is multiple simulator processes,
each owning one real robot in its local MJCF world and mirroring remote robots via
pose PDU.

For a two-robot case:

```text
Process A world:
  real:   TB3 Burger
  mirror: TB3 Waffle

Process B world:
  real:   TB3 Waffle
  mirror: TB3 Burger
```

Each process publishes its real robot pose and subscribes to the remote robot pose.
Control programs are separate controller processes.

Make explicit:

- simulator processes;
- Conductor owner;
- viewer owner;
- real robots;
- mirrored robots;
- published/subscribed PDU names;
- controller targets.

Only one simulator process should start Conductor. Other simulator processes use
the documented non-owner mode.

Do not describe a PDU-only external viewer as equivalent to a multi-process mirror
composition.

## Core Shape

Every Recipe should make these sections explicit when applicable:

- `goal`
- `feasibility`
- `validation`
- `constraints`
- `target_environment`
- `execution_environment`
- `agency_boundary` when human/external gates exist
- `process_topology` for multi-process Demos
- `components`
- `connections`
- `data_flow`
- `time_model`
- `artifact_sets`
- `artifacts`
- `missing_pieces`
- `demo`
- `demo.observability`
- `demo.verification_checks`
- `expected_result`
- `source_catalogs`
- `source_artifacts`

## Extending A Recipe

A Recipe may take everything it does not write from another Recipe with
`extends`. Use it when a repository needs the run contract of another
repository's Recipe plus a few sections of its own (for example a
component-owned section that switches an optional private component on or off),
instead of copying the whole Recipe.

```yaml
id: scenario-run
extends: ../../hakoniwa-urban-mobility/recipes/usecases/urban-car-rc.yaml
title: Run a scenario on the Urban car route
my_component:
  optional_camera: false
```

| Rule | Why |
|---|---|
| The path is relative to the extending Recipe file | Recipes never carry absolute paths |
| A top-level section the extending Recipe writes replaces the base's section whole; nothing is merged inside a section | The result is predictable from the two files alone |
| The base must not itself extend a Recipe (one level) | One place to look for the inherited contract |
| Repository-relative paths (`relative_to: recipe_repository`, launcher templates, `${RECIPE_REPOSITORY}`) resolve from the base Recipe's repository | The inherited sections were written for that repository |
| `id` is the extending Recipe's own; its workspace is `work/recipes/<id>` | Each Recipe keeps its own generated files and logs |

The loaded Recipe carries `extends` as the base Recipe's absolute path. Tools
that read a component-owned section get the merged Recipe from
`tools/recipe.py` (`load_recipe`).

## Isolate Foundation sources

To share a Business Pack checkout while building separate Foundation versions,
create a dedicated directory and set `HAKONIWA_FOUNDATION_SOURCE_ROOT` to its
absolute path in the environment used for plan, install, build and update.
For example, inside a Workspace on Linux or macOS run

```sh
mkdir -p "$HOME/arm-sources"
export HAKONIWA_FOUNDATION_SOURCE_ROOT="$HOME/arm-sources"
python3 tools/recipe.py plan --recipe recipes/examples/athrill-stm32-build.yaml
```

Recipe installation manages checkouts under that directory using the catalog
directory names. A clean checkout there may switch commits to satisfy a pin.
Use a separate source root per concurrent build. A missing or relative root
and redirected component directories are rejected. Unset the variable to
restore the default sibling paths. Recipe-local overrides remain independent.
Use separate Workspace work directories for incompatible builds. Receipt,
revision and capability checks still determine whether a rebuild is needed.

In a Recipe runtime environment, `${WORK_DIR}` is the selected Workspace work
directory (`HAKONIWA_WORK_DIR`, default `work`); use it for shared inputs such as
`${WORK_DIR}/inputs/...` instead of `${RECIPE_REPOSITORY}/work`.

In a Recipe runtime environment, `${FOUNDATION_SOURCE:athrill-target-stm32}`
selects the catalog checkout of a declared Foundation requirement. An isolated
plan acquires that source even with a satisfied binary receipt. Component
manifests continue to use resolved Recipe-local inputs (including overrides)
for Athrill and the topology viewer.

Keep source checkouts outside the Foundation build and install directories.
When an isolated update includes an installed dependent from another Recipe,
its generated manifest supplies the previous local inputs. If those paths
cannot be recovered, configure the owning Recipe before the update.

## Validate Recipe Files

Validate every Recipe under `recipes/examples` with:

```bash
ruby recipes/tools/validate_recipes.rb
```

To validate one or more Recipes stored elsewhere while still using this Business
Pack's Catalog, schema, and Foundation rules, pass their paths explicitly. The
files must follow this Business Pack Recipe schema (start from
`recipes/recipe-template.yaml`); a Recipe written in another repository's own
format is not checked by this validator:

```bash
ruby recipes/tools/validate_recipes.rb /path/to/recipe.yaml [/path/to/another.yaml]
```

## Layout

```text
recipes/
├── README.md
├── recipe-template.yaml
├── tools/
│   ├── recipe_extends.rb
│   └── validate_recipes.rb
└── examples/
    └── <recipe-id>.yaml
```

`agency_boundary` remains optional at the validator level for compatibility with
existing Recipes. New executable Recipes should include it whenever a meaningful
human or external gate exists.

### Preview or edit one Foundation revision offline

Use the current SHA from `outdated` and a reviewed replacement. Both must be
full 40-character Git SHAs. For example, with shell variables set to those
values and the declaring Recipe path, run the preview first.

```bash
python3 tools/recipe.py update-revision --recipe "$recipe" \
  --foundation hakoniwa-core-pro "$current" "$candidate"
python3 tools/recipe.py update-revision --recipe "$recipe" \
  --foundation hakoniwa-core-pro "$current" "$candidate" --write
git diff -- "$recipe"
```

The command edits only an existing `foundation_requirements.<component>.source.revision`
in a standalone Recipe. It rejects extending Recipes, generated requirements
overrides, catalog pins, linked files, stale inputs and ambiguous SHA literals
(including duplicates in comments, regardless of case). Keep the SHA quoted
if YAML would interpret it as a number. The editor reloads a temporary copy
through the Recipe and Foundation loaders before replacing the original.
A matching revision is a no-op. Avoid concurrent writers.

This operation does not query remotes or check whether the commit exists.
Verify the candidate separately. Consumers own related files and PRs. Run
`configure` separately to acquire sources and rebuild.

### Check pinned Git dependencies

Run `python3 tools/recipe.py outdated --recipe path/to/recipe.yaml` from
the Business Pack root to list full commit pins as JSON (schema version 1).
Use trusted Recipes and Git configuration. Only explicitly selected branches
are queried. For example, append `--track foundation/hakoniwa-core-pro=main`
or `--track local/model=main --track local/ros=jazzy` for matching IDs.
The kind is `foundation` for Recipe pins, `catalog` for catalog pins in the
dependency closure, and `local` for versioned Recipe-local Git pins, including
optional declarations. Use block YAML for Foundation pins. Generated inputs
are supported via `--foundation-requirements`.

Each row records the pin file and field, current SHA, source URL, selected
ref and candidate SHA. An unselected pin has status `unknown_tracking`.
Only credential-free HTTPS repository URLs with simple paths are supported.
Other URLs are omitted (`unsupported_url`). Exit 1 indicates an unsuccessful
selection (`missing_ref`, `lookup_failed` or unsupported URL), 2 an input
error. Both `unchanged` and `update_available` are successful checks. A
different SHA may also indicate a rewind. Consumers decide what to update.
No checkout, Recipe or receipt is updated. Plan and doctor remain offline.
See the [consumer workflow example](../examples/dependency-updates/README.md)
for scheduled previews and reviewable update PRs.
