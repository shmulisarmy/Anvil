from pathlib import Path
import unittest

import bytecode as ir
from ast_nodes import INT, STRING, VOID, ClassType, PointerType, TypeRef, UnionType
from diagnostics import SourceError
from ir_formatter import format_ir
from lower_ir import LocalVariable, lower_program
from parser import parse
from type_checker import check_program


def lower(source):
    program = parse(source)
    check_program(program)
    return lower_program(program.get_declaration("main"))


class LowerIRTests(unittest.TestCase):
    def test_union_cast_is_sized_and_linked(self):
        from linker import link
        main, = lower("function main() {\n u union[int, bool] = 1\n x := u as int\n}")
        pulls = [op for op in main.sized_instructions if isinstance(op, ir.DangerouslyPullValueOfTypeFromUnion)]
        self.assertEqual(len(pulls), 1)
        self.assertEqual(pulls[0].UnionSize, 2)
        self.assertEqual(pulls[0].TypeToPullOut, INT)
        self.assertIn(pulls[0], link([main]).instructions)
    def test_void_fallthrough_links_empty_callee(self):
       
        from linker import link
        main, noop = lower("function noop() {}\nfunction main() {\n noop()\n}")
        self.assertEqual(len(noop.sized_instructions), 1)
        noop_return = noop.sized_instructions[0]
        assert isinstance(noop_return, ir.ReturnInstruction)
        self.assertEqual(noop_return.value_type, 0)
        main_return = main.sized_instructions[-1]
        assert isinstance(main_return, ir.ReturnInstruction)
        self.assertEqual(main_return.value_type, 0)
        linked = link([main, noop])
        start = linked.function_starts[noop.function_id]
        self.assertTrue(any(isinstance(op, ir.LoadConstant) and op.value == start for op in linked.instructions))


    def test_function_ids_identify_concrete_instances(self):
        source = """
            interface Addable { __add__(other Self) Self }
            class Person {
                age int
                __add__(other Person) Person { return other }
            }
            type P = Person
            function add[T: Addable](a T, b T) T { return a + b }
            function main() {
                p := Person{23}
                add(1, 2)
                add(p, p)
                add[P](p, p)
                add(3, 4)
            }
        """
        for _ in range(2):
            functions = lower(source)
            self.assertEqual([f.function_id for f in functions], [0, 1, 2, 3])
            main, integers, people, overload = functions
            self.assertIs(integers.declaration, people.declaration)
            self.assertEqual(integers.type_arguments, (INT,))
            self.assertEqual(people.type_arguments[0].declaration.name, "Person")
            for code in (main.instructions, main.sized_instructions):
                self.assertEqual([op.function_id for op in code
                                  if isinstance(op, ir.PushFunctionReference)], [1, 2, 2, 1])
            self.assertEqual(overload.declaration.name, "__add__")
            for fn, expected in [(integers, None), (people, overload.function_id)]:
                op, = [i for i in fn.sized_instructions if isinstance(i, ir.BinaryOperation)]
                self.assertEqual(op.function_id, expected)

    def test_parameters_reserve_slots_before_body_locals(self):
        main, numbers, strings = lower("""
            class Box[T: any] {
                value T
                ready bool
            }
            function use[T: any](unused Box[T], count int) {
                while count > 0 {
                    saved := &count
                    count = count - 1
                }
            }
            function main() {
                n := 2
                use(Box[int]{1, n > 0}, n)
                use(Box[string]{"hi", n > 0}, n)
            }
        """)
        self.assertEqual(main.local_variables, {0: LocalVariable(0, 1)})
        for fn, size in [(numbers, 2), (strings, 5)]:
            self.assertEqual(fn.local_variables, {
                0: LocalVariable(0, size),
                1: LocalVariable(size, 1),
                2: LocalVariable(size + 1, 2),
            })
            self.assertEqual(fn.frame_size, size + 3)
            for op in fn.instructions:
                if isinstance(op, ir.placeLocalVariableAbsolutePointerOnStack):
                    self.assertIn(op.local_variable_id, fn.local_variables)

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
            self.assertIsInstance(i.instructions[2], ir.PushFunctionReference)
            self.assertEqual(i.instructions[3], ir.CallFunctionWithParamStacSize([t]))
            self.assertEqual(i.declaration.parameters[0].type, TypeRef("T"))
        self.assertEqual(instances[-1].instructions, [])
        recursive, = [op for op in instances[2].sized_instructions
                      if isinstance(op, ir.PushFunctionReference)]
        self.assertEqual(recursive.function_id, instances[2].function_id)
        self.assertEqual(instances[-1].local_variables, {0: LocalVariable(0, 4)})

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
        self.assertEqual(method.parameter_types, (box, STRING))
        self.assertEqual(method.local_variables, {
            0: LocalVariable(0, 1),  # this
            1: LocalVariable(1, 4),  # other
            2: LocalVariable(5, 2),  # saved
        })
        self.assertEqual(method.frame_size, 7)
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
        self.assertIn("Box[int]", text)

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
        instances = lower((examples / "addable.anvil").read_text())
        adds = [i for i in instances if i.declaration.name == "add"]
        overload, = [i for i in instances if i.declaration.name == "__add__"]
        counter = ClassType(overload.declaration.parent_scope, [])
        self.assertEqual(overload.parameter_types, (counter, counter))
        self.assertEqual([i.type_arguments for i in adds], [(counter,), (INT,), (STRING,)])
        for i in adds:
            t, = i.type_arguments
            function_id = overload.function_id if t == counter else None
            self.assertIn(ir.BinaryOperation("+", t, t, function_id=function_id), i.instructions)
        speakers = lower((examples / "speaker.anvil").read_text())
        self.assertEqual([i.declaration.name for i in speakers],
                         ["main", "introduce", "speak", "name", "print"])
        self.assertEqual([op.function_id for op in speakers[1].sized_instructions
                          if isinstance(op, ir.PushMethodReference)], [2, 3])

    def test_main_cannot_be_generic(self):
        with self.assertRaisesRegex(SourceError, "main cannot be generic"):
            lower("function main[T: any]() {}")

    def test_type_growth_reports_a_compiler_error(self):
        with self.assertRaisesRegex(SourceError, "nested too deeply"):
            lower("""
                function grow[T: any](x T) void { grow(&x) }
                function main() { grow(1) }
            """)
