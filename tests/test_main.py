import io
import subprocess
import sys
from main import run_file
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch


class MainTests(unittest.TestCase):
    def test_generic_paths_for_classes_and_functions(self):
        source = """
            class Box[T: any] { item T }
            class Pair[T: any, U: any] {
                first Box[T]
                second U
                third T
            }
            function pick[T: any](a Box[T], b T) T { return b }
            function main() void {}
        """
        with patch.object(Path, "read_text", return_value=source), redirect_stderr(io.StringIO()):
            program = run_file(Path("generic.anvil"))
        self.assertEqual(program.get_declaration("Box").generic_paths, {"T": [(0,)]})
        self.assertEqual(program.get_declaration("Pair").generic_paths, {"T": [(0, 0), (2,)], "U": [(1,)]})
        self.assertEqual(program.get_declaration("pick").generic_paths, {"T": [(0, 0), (1,)]})

    def test_run_shows_highlighted_source_before_output(self):
        import os
        from formatter import Formatter
        from parser import parse

        source = "function print[T:any](x T) { !!Builtin }\nfunction main() { print(73) }"
        console = io.StringIO()
        with (patch.object(Path, "read_text", return_value=source),
              patch.dict(os.environ, TERM="xterm", NO_COLOR=""),
              patch.object(console, "isatty", return_value=True),
              redirect_stderr(console), redirect_stdout(console)):
            run_file(Path("program.anvil"))
        expected = Formatter(color=True).format(parse(source))
        self.assertEqual(console.getvalue(), expected + "\n\n73\n")

    def test_cli_runs_requested_path_and_separates_ir(self):
        from tempfile import TemporaryDirectory

        compiler = Path(__file__).resolve().parents[1] / "main.py"
        with TemporaryDirectory() as d:
            path = Path(d) / "my example.anvil"
            path.write_text("function print[T:any](x T) { !!Builtin }\nfunction main() { print(73) }")
            result = subprocess.run([sys.executable, "-B", compiler, "--ir", path.name],
                                    cwd=d, text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout, "73\n")
            self.assertIn("IR  main()", result.stderr)
            self.assertIn(path.name, result.stderr)
            path.unlink()
            missing = subprocess.run([sys.executable, "-B", compiler, path.name],
                                     cwd=d, text=True, capture_output=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn(path.name, missing.stderr)
            self.assertNotIn("Traceback", missing.stderr)

    def test_picker_only_lists_compilable_programs_without_running_them(self):
        from tempfile import TemporaryDirectory
        from main import runnable_files

        with TemporaryDirectory() as d:
            root = Path(d)
            good = root / "examples" / "my example.anvil"
            good.parent.mkdir()
            good.write_text("function main() {}")
            (root / "library.anvil").write_text("function helper() {}")
            (root / "broken.anvil").write_text("function main() {")
            (root / "bad.anvil").write_text("function main() { missing = 3 }")
            (root / "args.anvil").write_text("function main(x int) {}")
            (root / "other.txt").write_text("function main() {}")
            with patch("main.Vm.run") as run, redirect_stderr(io.StringIO()) as listing:
                self.assertEqual(list(runnable_files(root)), [good])
                run.assert_not_called()
                self.assertEqual(listing.getvalue(), "")

    def test_interactive_fallback_runs_selection_with_flags(self):
        import os
        from main import cli

        path = Path(__file__).resolve().parents[1] / "examples/interfaces/addable.anvil"
        for args in ([], ["missing.anvil"], ["main.py"]):
            with (self.subTest(args=args), patch.object(sys, "argv", ["main.py", "--ir", *args]),
                  patch.dict(os.environ, TERM="dumb"), patch("main.runnable_files", return_value=[path]) as discover,
                  patch.object(sys, "stdin", io.StringIO("9\n1\n")), redirect_stderr(io.StringIO()),
                  patch.object(sys.stdin, "isatty", return_value=True),
                  patch.object(sys.stderr, "isatty", return_value=True),
                  patch("main.run_compiled") as run):
                cli()
                discover.assert_called_once_with(path.parents[1])
                self.assertIn("Select a file to run from examples", sys.stderr.getvalue())
                self.assertIn("  1  interfaces/addable.anvil", sys.stderr.getvalue())
                self.assertEqual(sys.stderr.getvalue().splitlines().count("function main() {"), 1)
                run.assert_called_once()
                self.assertIn("IR  main()", sys.stderr.getvalue())

    def test_numbered_menu_cancel(self):
        import os
        from main import select_file

        with (patch.dict(os.environ, TERM="dumb"), patch.object(sys, "stdin", io.StringIO("\n")),
              redirect_stderr(io.StringIO())):
            self.assertIsNone(select_file([Path("main.anvil")]))
