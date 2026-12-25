import unittest
from unittest.mock import patch

import generic_ir as ir
from ast_nodes import INT, STRING, UnionType
from generate_ir import generate_block_ir
from lower_ir import lower_to_sizes, specialize_function
from parser import parse
from tests.test_lower_ir import lower
from type_checker import check_program


class SizeLoweringTests(unittest.TestCase):
    def test_value_receiver_from_temporary_pointer_and_interface(self):
        main, read, via = lower("""
            interface Reader { read() string }
            class Box {
                text string
                read() string { return this.text }
            }
            function via[T: Reader](p pointer[T]) string { return p.read() }
            function main() {
                Box{"temporary"}.read()
                box := Box{"local"}
                p := &box
                p.read()
                via(p)
            }
        """)
        self.assertEqual(read.frame_size, 4)
        self.assertEqual([op.size for op in main.sized_instructions
                          if isinstance(op, ir.CallFunctionWithParamStacSize)], [4, 4, 2])
        self.assertEqual(via.sized_instructions[:3], [
            ir.PushLocalPointer(0), ir.DereferenceInstruction(2), ir.DereferenceInstruction(4),
        ])
        self.assertEqual(via.sized_instructions[3].function_id, read.function_id)
        self.assertEqual(via.sized_instructions[4], ir.CallFunctionWithParamStacSize(4))

    def test_generic_union_field_argument_and_return(self):
        main, wrap = lower("""
            class Box[T: any] {
                item union[T, string]
                count int
            }
            function wrap[T: any](x union[int, T]) union[int, T] { return x }
            function main() {
                box := Box[int]{count: 2, item: 1}
                wrap[union[int, string]](3 as union[int, string])
            }
        """)
        inner = UnionType([INT, STRING])
        code = main.sized_instructions
        self.assertEqual(code[:6], [
            ir.PushLocalPointer(0), ir.LoadConstant(INT), ir.LoadConstant(1),
            ir.AddUnionPadding(5, 1), ir.LoadConstant(2), ir.Store(6, 6),
        ])
        self.assertEqual(code[6:11], [
            ir.LoadConstant(inner), ir.LoadConstant(INT), ir.LoadConstant(3),
            ir.AddUnionPadding(5, 1), ir.AddUnionPadding(6, 5),
        ])
        self.assertEqual(code[-2:], [ir.CallFunctionWithParamStacSize(6), ir.DiscardValue(6)])
        self.assertEqual(wrap.sized_instructions, [
            ir.PushLocalPointer(0), ir.DereferenceInstruction(6), ir.ReturnInstruction(6),
        ])

    def test_union_assignment_and_return_use_destination_width(self):
        main, make = lower("""
            type U = union[int, string]
            function make() U { return 1 }
            function main() {
                x U = make()
                x = 2
            }
        """)
        self.assertEqual(make.sized_instructions, [
            ir.LoadConstant(INT), ir.LoadConstant(1), ir.AddUnionPadding(5, 1), ir.ReturnInstruction(5),
        ])
        self.assertEqual(main.sized_instructions[-5:], [
            ir.PushLocalPointer(0), ir.LoadConstant(INT), ir.LoadConstant(2),
            ir.AddUnionPadding(5, 1), ir.Store(5, 5),
        ])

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
            ir.PushLocalPointer(0),
            ir.AddOffset(2, 5), ir.AddOffset(4, 1),
            ir.DereferenceInstruction(1), ir.ReturnInstruction(1),
        ])
        self.assertEqual(main.frame_size, 7)
        self.assertEqual(main.sized_instructions[-2:], [
            ir.CallFunctionWithParamStacSize(11), ir.DiscardValue(1),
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
