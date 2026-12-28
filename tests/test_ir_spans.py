import unittest

import generic_ir as ir
from ast_nodes import INT, STRING
from generate_ir import generate_block_ir
from ir_formatter import format_ir
from lower_ir import specialize_function
from parser import parse
from type_checker import check_program


class IRSpanTests(unittest.TestCase):
    def test_nested_expressions_and_instruction_links(self):
        program = parse("function main() {\n    x := 1 + 2 * 3\n}", "/my project/main.anvil")
        check_program(program)
        fn = program.get_declaration("main")
        code = generate_block_ir(fn.body)
        stmt = "x := 1 + 2 * 3"
        self.assertEqual([op.span.text for op in code],
                         [stmt, stmt, "1", "2", "3", "2 * 3", "1 + 2 * 3", stmt])
        self.assertEqual(code[2], ir.LoadConstant(1))
        self.assertNotIn("span", repr(code[2]))
        listing = format_ir(fn, code, color=True)
        self.assertEqual(listing.count("main.anvil:2\033"), 1)
        self.assertIn("cursor://file/my%20project/main.anvil:2:14", listing)

    def test_field_read_and_assignment(self):
        program = parse("""
            class Box { value int }
            function update(b Box) {
                b.value = b.value + 1
            }
        """)
        check_program(program)
        fn = program.get_declaration("update")
        code = generate_block_ir(fn.body)
        self.assertEqual([op.span.text for op in code], [
            "b", "b.value", "b", "b.value", "b.value",
            "1", "b.value + 1", "b.value = b.value + 1",
        ])
        self.assertIs(code[4].span, fn.body.statements[0].value.left.span)

    def test_specialization_preserves_spans_and_rebuilds_labels(self):
        program = parse("""
            function visit[T: any](x T, n int) {
                while n > 0 && n < 5 {
                    if n == 2 { return }
                    n = n - 1
                }
            }
        """)
        check_program(program)
        fn = program.get_declaration("visit")
        code = generate_block_ir(fn.body)
        self.assertTrue(all(op.span for op in code))
        for actual in (INT, STRING):
            lowered = specialize_function(fn, (actual,), code)
            for before, after in zip(code, lowered.instructions, strict=True):
                self.assertIs(before.span, after.span)
                if isinstance(after, ir.Label):
                    self.assertIsNot(before, after)
                if isinstance(after, (ir.Jump, ir.JumpIfZero)):
                    self.assertIn(after.target, lowered.instructions)
            listing = format_ir(fn, lowered.instructions)
            self.assertIn("// <string>:5  n = n - 1", listing)
            self.assertNotIn("SourceRange", listing)
