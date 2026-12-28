import io
import runpy
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from compile import get_expression_type
from diagnostics import SourceError
from parser import parse
from utils import highlight_range


class DiagnosticTests(unittest.TestCase):
    def test_nested_ranges(self):
        source = 'function f(x Box[int]) { return make[int](x.item).n + 2 }'
        program = parse(source)
        func, = program.declarations
        ret, = func.body.statements
        binary = ret.value
        call = binary.left.object
        self.assertEqual(program.span.text, source)
        self.assertEqual(func.parameters[0].span.text, 'x Box[int]')
        self.assertEqual(func.parameters[0].type.arguments[0].span.text, 'int')
        self.assertEqual(ret.span.text, 'return make[int](x.item).n + 2')
        self.assertEqual(binary.span.text, 'make[int](x.item).n + 2')
        self.assertEqual(call.span.text, 'make[int](x.item)')
        self.assertEqual(call.callee.span.text, 'make')
        self.assertEqual(call.arguments[0].span.text, 'x.item')

    def test_unknown_class(self):
        func, = parse('function f() {\n    return Person{}\n}', 'test.anvil').declarations
        with self.assertRaises(SourceError) as caught:
            get_expression_type(func.body, func.body.statements[0].value)
        error = caught.exception
        self.assertEqual(error.format(), "test.anvil:2:12: error: Unknown name 'Person'\n"
                         "2 |     return Person{}\n  |            ^^^^^^")
        self.assertIn('return \033[1;31mPerson\033[0m{}', error.format(color=True))

    def test_multiline_range(self):
        func, = parse('function f() {\n\treturn add(\n\t\t1, 2)\n}').declarations
        call = func.body.statements[0].value
        message = call.error('Invalid call').format()
        self.assertIn('2 |     return add(\n  |            ^^^^\n3 |         1, 2)\n  | ^^^^^^^^^^^^^', message)

    def test_eof(self):
        with self.assertRaises(SourceError) as caught:
            parse('function f() {\n', 'test.anvil')
        self.assertEqual(caught.exception.format(), "test.anvil:2:1: error: Expected '}'\n2 | \n  | ^")

    def test_highlight_range(self):
        self.assertEqual(highlight_range('a + b', 2, 3), 'a \033[1;31m+\033[0m b')
        self.assertEqual(highlight_range('abc', 1, 1), 'abc')

    def test_cli_reports_without_traceback(self):
        for source, message in [('function main() { x := ) }', 'Expected an expression'),
                                ('function main() { missing = 3 }', "Unknown name 'missing'")]:
            stderr = io.StringIO()
            with patch.object(Path, 'read_text', return_value=source), redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as caught:
                    with patch.object(sys, "argv", ["main.py", "main.anvil"]):
                        runpy.run_path(str(Path(__file__).resolve().parents[1] / "main.py"), run_name="__main__")
            self.assertEqual(caught.exception.code, 1)
            self.assertIn(message, stderr.getvalue())
            self.assertNotIn('Traceback', stderr.getvalue())
            self.assertNotIn('\033', stderr.getvalue())

    def test_cli_reports_each_bad_assignment(self):
        source = """class Box[T: any] { item T }
function main() void {
    b := Box{item: 1}
    b.item = "first"
    if 1 > 0 {
        b.item = "3"
    }
    b.item = 3
}"""
        stderr = io.StringIO()
        with patch.object(Path, "read_text", return_value=source), redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                with patch.object(sys, "argv", ["main.py", "main.anvil"]):
                    runpy.run_path(str(Path(__file__).resolve().parents[1] / "main.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 1)
        output = stderr.getvalue()
        self.assertEqual(output.count("Expected int, got string"), 2)
        self.assertIn('main.anvil:6:18:', output)
        self.assertIn('6 |         b.item = "3"\n  |                  ^^^', output)
