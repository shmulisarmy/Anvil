from pathlib import Path
import unittest

import generic_ir as ir
from ast_nodes import INT, STRING, VOID, ClassType, PointerType, TypeRef, UnionType
from diagnostics import SourceError
from ir_formatter import format_ir
from lower_ir import lower_program
from parser import parse
from type_checker import check_program


def lower(source):
    program = parse(source)
    check_program(program)
    return lower_program(program.get_declaration("main"))


class LowerIRTests(unittest.TestCase):
    def test_fifo_transitive_calls_recursion_and_alias_deduplication(self):
        instances = lower("""
            type Number = int
            function leaf[T: any](x T) { !!Builtin }
            function relay[T: any](x T) { leaf(x) }
            function unused() {}
            function loop(n int) {
                if n > 0 { loop(n - 1) }
            }
            function main() {
                relay[Number](1)
                relay(2)
                loop(3)
                relay("hi")
                leaf(4)
            }
        """)
        self.assertEqual([(i.declaration.name, i.type_arguments) for i in instances], [
            ("main", ()), ("relay", (INT,)), ("loop", ()), ("relay", (STRING,)),
            ("leaf", (INT,)), ("leaf", (STRING,)),
        ])
        for i, t in [(instances[1], INT), (instances[3], STRING)]:
            self.assertEqual(i.parameter_types, (t,))
            self.assertEqual(i.return_type, VOID)
            self.assertEqual(i.instructions[1], ir.DereferenceInstruction(t))
            self.assertEqual(i.instructions[2].type_arguments, (t,))
            self.assertEqual(i.instructions[2].arguments, [t])
            self.assertEqual(i.instructions[3], ir.CallFunctionWithParamStacSize([t]))
            self.assertEqual(i.declaration.parameters[0].type, TypeRef("T"))
        self.assertEqual(instances[-1].instructions, [])

    def test_nested_fields_method_parameters_and_local_types(self):
        main, method, echo = lower("""
            class Box[T: any] {
                item T
                take[U: any](other U) pointer[T] {
                    saved := &this.item
                    echo(other)
                    return saved
                }
            }
            function echo[T: any](x T) T { return x }
            function main() {
                box := Box[int]{1}
                box.take("text")
            }
        """)
        box = ClassType(method.declaration.parent_scope, [INT])
        self.assertEqual(method.type_arguments, (INT, STRING))
        self.assertEqual(method.parameter_types, (PointerType(box), STRING))
        self.assertEqual(method.return_type, PointerType(INT))
        self.assertEqual(echo.type_arguments, (STRING,))
        self.assertIn(ir.DeclareLocal(2, PointerType(INT)), method.instructions)
        self.assertIn(ir.AddOffset(ir.FieldOffset(box, "item"), INT), method.instructions)
        self.assertIn(ir.Store(PointerType(INT), PointerType(INT)), method.instructions)
        self.assertIn(ir.DiscardValue(STRING), method.instructions)
        self.assertIn(ir.ReturnInstruction(PointerType(INT)), method.instructions)
        self.assertIn(ir.DiscardValue(PointerType(INT)), main.instructions)
        text = format_ir(method.declaration, method.instructions,
                         type_arguments=method.type_arguments)
        self.assertIn("Box.take[int, string]()", text)
        self.assertIn("pointer[Box[int]]", text)

    def test_recursive_generic_labels_and_nested_union(self):
        _, a, b = lower("""
            function visit[T: any](x T, n int) {
                v union[string, pointer[T]]
                if n > 0 { visit(x, n - 1) }
            }
            function main() {
                visit(1, 2)
                visit("hi", 2)
            }
        """)
        labels = []
        for instance, t in [(a, INT), (b, STRING)]:
            self.assertEqual(instance.instructions[0].type, UnionType([STRING, PointerType(t)]))
            label, = [op for op in instance.instructions if isinstance(op, ir.Label)]
            jump, = [op for op in instance.instructions if isinstance(op, ir.JumpIfZero)]
            self.assertIs(jump.target, label)
            labels.append(label)
        self.assertIsNot(*labels)

    def test_concrete_operators_and_interface_methods(self):
        examples = Path(__file__).resolve().parents[1] / "examples" / "interfaces"
        instances = lower((examples / "addable.code").read_text())
        adds = [i for i in instances if i.declaration.name == "add"]
        overload, = [i for i in instances if i.declaration.name == "__add__"]
        counter = ClassType(overload.declaration.parent_scope, [])
        self.assertEqual([i.type_arguments for i in adds], [(counter,), (INT,), (STRING,)])
        for i in adds:
            t, = i.type_arguments
            self.assertIn(ir.BinaryOperation("+", t, t), i.instructions)
        speakers = lower((examples / "speaker.code").read_text())
        self.assertEqual([i.declaration.name for i in speakers],
                         ["main", "introduce", "speak", "name", "print"])

    def test_main_cannot_be_generic(self):
        with self.assertRaisesRegex(SourceError, "main cannot be generic"):
            lower("function main[T: any]() {}")

    def test_type_growth_reports_a_compiler_error(self):
        with self.assertRaisesRegex(SourceError, "nested too deeply"):
            lower("""
                function grow[T: any](x T) void { grow(&x) }
                function main() { grow(1) }
            """)
