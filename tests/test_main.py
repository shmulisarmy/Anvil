import io
import runpy
import unittest
from contextlib import redirect_stdout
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
        with patch.object(Path, "read_text", return_value=source), redirect_stdout(io.StringIO()):
            program = runpy.run_path(str(Path(__file__).resolve().parents[1] / "main.py"))["program"]
        self.assertEqual(program.get_declaration("Box").generic_paths, {"T": [(0,)]})
        self.assertEqual(program.get_declaration("Pair").generic_paths, {"T": [(0, 0), (2,)], "U": [(1,)]})
        self.assertEqual(program.get_declaration("pick").generic_paths, {"T": [(0, 0), (1,)]})
