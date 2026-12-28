import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from formatter import Formatter
from main import cli
from parser import parse


class FormatterTests(unittest.TestCase):
    def test_depth_and_precedence(self):
        stmt = parse("function f() { while b { x = (x + y) * (a - (b - c)) } }").declarations[0].body.statements[0]
        self.assertEqual(Formatter().format(stmt, depth=1),
                         "    while b {\n        x = (x + y) * (a - (b - c))\n    }")

    def test_round_trip(self):
        program = parse(r'''
            class Box[T: any] {
                item T
                get[U: any](u U) T { return this.item }
            }
            function main() {
                takes_union[union[Person, string]](p as union[Person, string])
                x = (a + b) as T
                y = *(p as P) + (q as Q).item
                while b {
                    if (Box{item: 1}).item > 0 { *p = (*q).item }
                    else if a { return f[int](x: "a\"b\n") }
                    else { return }
                }
            }
        ''')
        plain = Formatter().format(program)
        self.assertEqual(parse(plain), program)
        colored = Formatter(color=True).format(program)
        self.assertIn("\033[", colored)
        self.assertEqual(re.sub(r"\033\[[0-9;]+m", "", colored), plain)

    def test_cli_preserves_written_generics(self):
        source = """interface any {}
            function id[T: any](x T) { return x }
            function main() {
                x := id(1)
                x = id[int](2)
            }"""
        output = io.StringIO()
        with (patch.object(Path, "read_text", return_value=source), redirect_stderr(output),
              patch.object(sys, "argv", ["main.py", "generic.anvil"])):
            cli()
        self.assertEqual(parse(output.getvalue()), parse(source))
