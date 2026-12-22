import re
import unittest

from ast_nodes import Block, FunctionDecl, TypeRef
import generic_ir as ir
from ir_formatter import format_ir
from parser import parse


class IRFormatterTests(unittest.TestCase):
    def test_source_link_opens_statement_in_cursor(self):
        fn = parse("function main() {\n    a := 1\n}", "/my project/main.code").get_declaration("main")
        args = fn, [ir.LoadConstant(1)], {0: fn.body.statements[0]}
        plain = format_ir(*args)
        self.assertIn("// main.code:2  a := 1", plain)
        self.assertNotIn("\033", plain)
        colored = format_ir(*args, color=True)
        self.assertIn("\033]8;;cursor://file/my%20project/main.code:2:5\033\\", colored)
        self.assertIn("\033]8;;\033\\  a := ", colored)

    def test_highlighting_preserves_columns_and_label_targets(self):
        fn = FunctionDecl("main", {}, [], None, Block([]))
        head, done = ir.Label(), ir.Label()
        code = [head, ir.LoadConstant(0), ir.JumpIfZero(done), ir.Jump(head),
                done, ir.ReturnInstruction(None)]
        plain = format_ir(fn, code, {})
        colored = format_ir(fn, code, {}, color=True)
        self.assertIn("\033[", colored)
        self.assertEqual(re.sub(r"\033\[[0-9;]+m", "", colored), plain)
        self.assertIn("JumpIfZero(target=Label@4)", plain)
        self.assertIn("Jump(target=Label@0)", plain)
        self.assertIn("4  Label@4", plain)
        self.assertIn("ReturnInstruction(value_type=None)", plain)
        self.assertNotIn("0x", plain)

    def test_compact_calls_and_escaped_strings(self):
        fn = FunctionDecl("show", {}, [], None, Block([]))
        ref = TypeRef("Box", [TypeRef("int")])
        code = [ir.LoadConstant("a\nb"), ir.PushFunctionReference(fn, [ref], (ref,)),
                ir.CallFunctionWithParamStacSize([ref]), ir.DiscardValue(ref),
                ir.ReturnInstruction(ref)]
        plain = format_ir(fn, code, {})
        self.assertIn(r'"a\nb"', plain)
        self.assertIn("PushFunctionReference(callee=show, arguments=[Box[int]], type_arguments=(Box[int],))", plain)
        self.assertIn("CallFunctionWithParamStacSize(size=[Box[int]])", plain)
        self.assertNotIn("FunctionDecl", plain)
