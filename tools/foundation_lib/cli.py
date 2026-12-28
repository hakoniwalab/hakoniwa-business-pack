"""Argument parsing and command dispatch for tools/foundation.py."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import ModuleType

from workdir import resolve_work_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage the Business Pack local Hakoniwa Foundation workspace"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for command, help_text in (
        ("paths", "resolve workspace paths without creating directories"),
        ("prepare", "create the reusable Foundation and Recipe workspace"),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        subparser.add_argument("--recipe-id", required=True)
        subparser.add_argument("--json", action="store_true", dest="json_output")

    toolchain = subparsers.add_parser(
        "toolchain",
        help="persist explicit host toolchain selection under work/foundation/config",
    )
    toolchain.add_argument("--recipe-id", required=True)
    toolchain.add_argument("--install-dir", default=None)
    selection = toolchain.add_mutually_exclusive_group(required=True)
    selection.add_argument("--vcpkg-root")
    selection.add_argument(
        "--zig",
        action="store_true",
        help="build on Windows with Zig and Ninja, without Visual Studio and vcpkg",
    )
    toolchain.add_argument(
        "--boost-include-dir",
        help="with --zig: the directory that holds boost/asio.hpp",
    )

    doctor = subparsers.add_parser(
        "doctor",
        help="inspect Recipe requirements against installed Component Receipts",
    )
    doctor.add_argument("--recipe", required=True)
    doctor.add_argument("--install-dir", default=None)
    doctor.add_argument("--json", action="store_true", dest="json_output")

    preflight = subparsers.add_parser(
        "windows-preflight",
        help="check the current x64 MSVC build shell before configuring a Recipe",
    )
    preflight.add_argument("--recipe", required=True)
    preflight.add_argument("--install-dir", default=None)
    preflight.add_argument("--json", action="store_true", dest="json_output")

    plan = subparsers.add_parser(
        "plan",
        help="show dependency-ordered Foundation build/install actions",
    )
    plan.add_argument("--recipe", required=True)
    plan.add_argument("--install-dir", default=None)
    plan.add_argument("--catalog", default=None)
    plan.add_argument("--force", action="append", default=[])
    plan.add_argument("--json", action="store_true", dest="json_output")

    build = subparsers.add_parser(
        "build",
        help="execute the dependency-ordered plan and verify installed receipts",
    )
    build.add_argument("--recipe", required=True)
    build.add_argument("--install-dir", default=None)
    build.add_argument("--catalog", default=None)
    build.add_argument("--force", action="append", default=[])

    update = subparsers.add_parser(
        "update", help="rebuild changed local Foundation sources and their installed dependents"
    )
    update.add_argument("--recipe", required=True)
    update.add_argument("--install-dir", default=None)
    update.add_argument("--catalog", default=None)
    update.add_argument("--force", action="append", default=[])
    update.add_argument("--dry-run", action="store_true")
    update.add_argument("--consumer-dir", action="append", default=[], type=Path)

    return parser


def run(argv: list[str] | None, api: ModuleType) -> int:
    args = build_parser().parse_args(argv)
    if args.command in {"toolchain", "doctor", "plan", "build"}:
        api.warn_if_workspace_invalid(api.repository_root())
    try:
        if args.command in {"doctor", "windows-preflight", "plan", "build", "update"}:
            root = api.repository_root()
            recipe = Path(args.recipe)
            if not recipe.is_absolute():
                recipe = (Path.cwd() / recipe).resolve()
            work_root = resolve_work_dir(root)
            prefix = (
                Path(args.install_dir).resolve()
                if args.install_dir
                else work_root / "foundation" / "install"
            )
            if args.command == "windows-preflight":
                from foundation_lib.windows_preflight import run_preflight

                return run_preflight(recipe, prefix, args.json_output)
            if args.command in {"plan", "build", "update"}:
                catalog = (
                    Path(args.catalog).resolve()
                    if args.catalog
                    else root / "catalog" / "foundation-components.json"
                )
                components = api.load_build_catalog(catalog)
                if args.command == "update":
                    from foundation_lib.update import run_update

                    paths = api.resolve_workspace(
                        root, api.validate_recipe_id(recipe.stem), prefix.parent
                    )
                    if prefix.name != "install" or prefix != paths.install_prefix:
                        raise api.FoundationError(
                            "update install prefix must be <workdir>/<foundation-name>/install"
                        )
                    return run_update(api, recipe, paths, components, args)
                result = api.create_build_plan(
                    recipe,
                    prefix,
                    components,
                    root,
                    set(args.force),
                )
                if args.command == "plan":
                    api.validate_build_plan_sources(result)
                api.print_build_plan(
                    result, getattr(args, "json_output", False)
                )
                if args.command == "plan":
                    return 2 if result["blocked"] else 0
                paths = api.resolve_workspace(
                    root,
                    api.validate_recipe_id(recipe.stem),
                    prefix.parent,
                )
                if prefix.name != "install" or prefix != paths.install_prefix:
                    raise api.FoundationError(
                        "build install prefix must be "
                        "<workdir>/<foundation-name>/install"
                    )
                final = api.execute_build_plan(result, paths)
                api.print_inspection(final, False)
                return 0
            result = api.inspect_foundation(
                recipe, prefix, validate_core_config=True
            )
            api.print_inspection(result, args.json_output)
            return 0 if result["status"] == "SATISFIED" else 1
        root = api.repository_root()
        if args.command == "toolchain" and args.install_dir:
            prefix = Path(args.install_dir).resolve()
            paths = api.resolve_workspace(root, args.recipe_id, prefix.parent)
            if prefix.name != "install" or prefix != paths.install_prefix:
                raise api.FoundationError(
                    "toolchain install prefix must be "
                    "<workdir>/<foundation-name>/install"
                )
        else:
            paths = api.resolve_workspace(root, args.recipe_id)
        if args.command == "toolchain":
            if args.zig != bool(args.boost_include_dir):
                raise api.FoundationError(
                    "--zig and --boost-include-dir are used together"
                )
            if args.zig:
                output = api.configure_foundation_zig(
                    paths, Path(args.boost_include_dir)
                )
            else:
                output = api.configure_foundation_toolchain(
                    paths, Path(args.vcpkg_root)
                )
            print(f"Foundation toolchain: {output}")
            for key, value in api.load_foundation_toolchain(paths).items():
                print(f"{key}: {value}")
            return 0
        if args.command == "prepare":
            api.prepare_workspace(paths)
        api.print_paths(paths, args.json_output)
        return 0
    except api.FoundationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
