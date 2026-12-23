import unittest
from unittest.mock import patch

import generic_ir as ir
from ast_nodes import INT, STRING
from generate_ir import generate_block_ir
from lower_ir import lower_to_sizes, specialize_function
from parser import parse
from tests.test_lower_ir import lower
from type_checker import check_program


class SizeLoweringTests(unittest.TestCase):
    def test_specialization_needs_no_layout_and_remains_available(self):
        program = parse("""
            function copy[T: any](x T) T {
                y := x
                return y
            }
        """)
        check_program(program)
        fn = program.get_declaration("copy")
        template = generate_block_ir(fn.body)
        for actual, width in [(INT, 1), (STRING, 4)]:
            with patch("lower_ir.get_size", side_effect=AssertionError):
                typed = specialize_function(fn, (actual,), template)
            result = lower_to_sizes(typed)
            self.assertEqual(typed.instructions[0], ir.DeclareLocal(1, actual))
            self.assertEqual(typed.instructions[-1], ir.ReturnInstruction(actual))
            self.assertEqual(result.frame_size, 2 * width)
            self.assertEqual(result.sized_instructions, [
                ir.PushLocalPointer(width), ir.PushLocalPointer(0),
                ir.DereferenceInstruction(width), ir.Store(width, width),
                ir.PushLocalPointer(width), ir.DereferenceInstruction(width),
                ir.ReturnInstruction(width),
            ])
            for old, new in zip(typed.instructions[1:], result.sized_instructions, strict=True):
                self.assertIsNotNone(old.span)
                self.assertIs(old.span, new.span)

    def test_nested_generic_field_offsets_and_receiver_size(self):
        main, read = lower("""
            class Box[T: any] {
                prefix T
                value int
            }
            class Record[T: any] {
                link pointer[int]
                box Box[T]
                read(unused string) int { return this.box.value }
            }
            function main() {
                r Record[string]
                r.read("test")
            }
        """)
        self.assertEqual(read.sized_instructions, [
            ir.PushLocalPointer(0), ir.DereferenceInstruction(2),
            ir.AddOffset(2, 5), ir.AddOffset(4, 1),
            ir.DereferenceInstruction(1), ir.ReturnInstruction(1),
        ])
        self.assertEqual(main.frame_size, 7)
        self.assertEqual(main.sized_instructions[-2:], [
            ir.CallFunctionWithParamStacSize(6), ir.DiscardValue(1),
        ])
        self.assertEqual(main.sized_instructions[-3].type_arguments, (STRING,))

    def test_loop_labels_and_zero_slot_calls(self):
        main, stop = lower("""
            function stop() { return }
            function main() {
                i := 0
                while i < 2 {
                    step := 1
                    i = i + step
                }
                stop()
            }
        """)
        self.assertEqual(main.frame_size, 2)
        self.assertEqual(stop.sized_instructions, [ir.ReturnInstruction(0)])
        self.assertEqual(main.sized_instructions[-1], ir.CallFunctionWithParamStacSize(0))
        self.assertIn(ir.BinaryOperation("<", INT, INT), main.sized_instructions)
        for op in main.sized_instructions:
            self.assertNotIsInstance(op, (ir.DeclareLocal, ir.placeLocalVariableAbsolutePointerOnStack))
            if isinstance(op, (ir.Jump, ir.JumpIfZero)):
                self.assertIn(op.target, main.sized_instructions)
