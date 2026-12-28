import argparse
import os
from pathlib import Path
import subprocess
import sys

from ast_nodes import FunctionDecl
from formatter import Formatter
from diagnostics import SourceError
from ir_formatter import format_ir
from linker import link
from lower_ir import lower_program
from parser import parse
from type_checker import check_program
from vm import Vm


def use_color(stream) -> bool:
    return stream.isatty() and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"


def report(error: SourceError) -> None:
    print(error.format(color=use_color(sys.stderr)), file=sys.stderr)


class CheckErrors(Exception):
    def __init__(self, errors):
        self.errors = errors


def compile_file(path: Path, *, show_source=False, show_ir=False, debug=False):
    if path.suffix != ".anvil":
        raise SourceError(f"Expected an .anvil file, got {path}", None)
    program = parse(path.read_text(encoding="utf-8"), str(path))
    if show_source or debug:
        # Render before type checking fills in inferred type arguments.
        source = Formatter(color=use_color(sys.stderr)).format(program)
        print(source, end="\n\n", file=sys.stderr, flush=True)

    main = program.get_declaration("main")
    if not isinstance(main, FunctionDecl):
        raise program.error("Expected a main function")

    if main.parameters or main.is_builtin:
        raise main.error("Expected a main function with no arguments and a body")

    errors = []
    check_program(program, errors)
    if errors:
        raise CheckErrors(errors)

    lowered = lower_program(main)
    if show_ir or debug:
        for instance in lowered:
            listing = format_ir(instance.declaration, instance.sized_instructions,
                                color=use_color(sys.stderr), function_id=instance.function_id,
                                type_arguments=instance.type_arguments)
            print("\n" + listing, file=sys.stderr)

    linked = link(lowered)
    start = linked.function_starts[lowered[0].function_id]
    return program, linked, start


def run_file(path: Path, *, show_ir=False, debug=False):
    try:
        program, linked, start = compile_file(path, show_source=True, show_ir=show_ir, debug=debug)
    except CheckErrors as failure:
        for error in failure.errors:
            report(error)
        raise SystemExit(1) from None
    run_compiled(linked, start, debug=debug)
    return program


def run_compiled(linked, start, *, debug=False):
    vm = Vm(linked.instructions, start,
            stack=[0] * linked.frame_sizes_by_start[start],
            builtins=linked.builtins, frame_sizes_by_start=linked.frame_sizes_by_start)
    vm.run(trace=debug)
    if debug:
        print(f"{vm.heap=}", file=sys.stderr)


EXAMPLES = Path(__file__).resolve().parent / "examples"


def runnable_files(root: Path):
    for directory, folders, files in root.walk():
        folders[:] = sorted(name for name in folders
                            if not name.startswith(".") and name not in {"node_modules", "__pycache__", "venv"})
        for name in sorted(files):
            path = directory / name
            if name.startswith(".") or path.suffix != ".anvil" or path.is_symlink() or not path.is_file():
                continue
            try:
                compile_file(path)
            except (OSError, UnicodeError, SourceError, CheckErrors):
                continue
            yield path


def select_file(paths: list[Path]) -> Path | None:
    title = "Select a file to run from examples"
    if os.getenv("TERM") != "dumb":
        try:
            result = subprocess.run(
                ["fzf", "--layout=reverse", "--prompt=Search > ", "--header-first", "--read0", "--print0",
                 f"--header={title}\nType to search   ↑ ↓ move   Enter run   Esc cancel"],
                input=b"\0".join(map(os.fsencode, paths)), stdout=subprocess.PIPE,
                env={**os.environ, "FZF_DEFAULT_OPTS": "", "FZF_DEFAULT_OPTS_FILE": ""},
            )
        except FileNotFoundError:
            pass
        else:
            if result.returncode == 0:
                return Path(os.fsdecode(result.stdout.rstrip(b"\0")))
            if result.returncode in (1, 130):
                return None

    print(title, file=sys.stderr)
    for index, path in enumerate(paths, 1):
        print(f"  {index:2}  {path}", file=sys.stderr)
    while True:
        print("Enter a number or press Enter to cancel: ", end="", file=sys.stderr, flush=True)
        answer = sys.stdin.readline().strip()
        if not answer or answer.lower() == "q":
            return None
        try:
            number = int(answer)
        except ValueError:
            continue
        if 1 <= number <= len(paths):
            return paths[number - 1]


def cli():
    parser = argparse.ArgumentParser(prog="anvil", description="Compile and run an Anvil program.")
    parser.add_argument("file", nargs="?", type=Path,
                        help="Path to an .anvil program, or omit to select a file from examples")
    parser.add_argument("--ir", action="store_true", help="Show specialized instructions on stderr")
    parser.add_argument("--debug", action="store_true", help="Show IR, VM trace and memory on stderr")
    args = parser.parse_args()
    interactive = sys.stdin.isatty() and sys.stderr.isatty()
    path = args.file
    while True:
        if path is not None:
            try:
                _, linked, start = compile_file(path, show_source=True, show_ir=args.ir, debug=args.debug)
            except SourceError as error:
                report(error)
            except CheckErrors as failure:
                for error in failure.errors:
                    report(error)
            except (OSError, UnicodeError) as error:
                if not interactive:
                    parser.error(str(error))
                print(error, file=sys.stderr)
            else:
                run_compiled(linked, start, debug=args.debug)
                return
            if not interactive:
                raise SystemExit(1)
        elif not interactive:
            parser.error("Provide an .anvil file or run in a terminal to choose one")

        paths = [file.relative_to(EXAMPLES) for file in runnable_files(EXAMPLES)]
        if not paths:
            parser.exit(1, f"No runnable .anvil programs found in {EXAMPLES}\n")
        try:
            path = select_file(paths)
        except KeyboardInterrupt:
            raise SystemExit(130) from None
        if path is None:
            return
        path = EXAMPLES / path


if __name__ == "__main__":
    cli()
