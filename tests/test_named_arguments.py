import unittest

from ast_nodes import Dereference, Identifier, Integer, NamedArgument, String, TypeRef
from compile import resolve_call, resolve_literal
from diagnostics import SourceError
from parser import parse
from type_checker import check_program


PAIR = """
class Pair[T: any, U: any] {
    first T
    second U
}
function pair[T: any, U: any](first T, second U) Pair[T, U] {
    return Pair{second: second, first: first}
}
"""


class NamedArgumentTests(unittest.TestCase):
    def check(self, body, declarations=PAIR):
        program = parse(declarations + "\nfunction main() {\n" + body + "\n}", "args.anvil")
        check_program(program)
        return program.get_declaration("main").body

    def test_source_order_preserved_and_inference_uses_declaration_order(self):
        scope = self.check("""
            p := Pair{second: "s", first: 1}
            q := pair(second: "s", first: 1)
        """)
        p, q = scope.statements
        expected = TypeRef("Pair", [TypeRef("int"), TypeRef("string")])
        self.assertEqual(p.type, expected)
        self.assertEqual(q.type, expected)
        literal, call = p.initializer, q.initializer
        for _ in range(2):
            self.assertEqual(resolve_literal(scope, literal)[1], [Integer(1), String("s")])
            self.assertEqual(resolve_call(scope, call).arguments, [Integer(1), String("s")])
            for supplied in (literal.elements, call.arguments):
                self.assertEqual(supplied[0], NamedArgument("second", String("s")))
                self.assertEqual(supplied[0].span.text, 'second: "s"')
                self.assertEqual(supplied[0].value.span.text, '"s"')

    def test_mixed_nested_and_explicit(self):
        self.check("""
            x int = pick(0, last: "z", p: pair(second: "s", first: 2))
            y := Pair[int, string]{1, second: "s"}
            z := pair[int, string](second: "s", first: 1)
            f := Triple{1, last: "s", middle: 2}
        """, PAIR + """
            function pick[T: any](zero int, p Pair[T, string], last string) { return p.first }
            class Triple { first int
                middle int
                last string }
        """)

    def test_generic_method_and_implicit_receiver(self):
        scope = self.check("""
            b := Box[int]{}
            x string = b.pick(value: "yes", key: 1)
            p pointer[Box[int]]
            y string = p.pick[string](value: "yes", key: 1)
        """, """
            class Box[T: any] {
                pick[U: any](key T, value U) U { return value }
            }
        """)
        for i, receiver in [(1, Identifier("b")), (3, Dereference(Identifier("p")))]:
            call = scope.statements[i].initializer
            resolved = resolve_call(scope, call)
            self.assertEqual(resolved.arguments, [receiver, Integer(1), String("yes")])
            self.assertEqual(resolved.type_arguments, [TypeRef("int"), TypeRef("string")])
            self.assertEqual(len(call.arguments), 2)

    def test_interface_uses_declared_names_and_builtin(self):
        self.check("""
            x int = read(p: P{})
            print(item: x)
            y int = x.__add__(other: 1)
        """, """
            interface Reader { get(index int, label string) int }
            class P { get(i int, s string) int { return i } }
            function read[T: Reader](p T) { return p.get(label: "a", index: 1) }
            function print[T: any](item T) { !!Builtin }
        """)

    def test_argument_errors_match_for_calls_and_literals(self):
        for args, message, span in [
            ("first: 1, 2", "Positional", "2"),
            ("1, first: 2", "Duplicate", "first: 2"),
            ("first: 1, first: 2", "Duplicate", "first: 2"),
            ("extra: 1, first: 2", "has no", "extra: 1"),
            ("second: 1", "missing first", None),
            ("", "Expected 2", None),
            ("1, 2, 3", "Expected 2", None),
        ]:
            for expr in [f"Pair{{{args}}}", f"pair({args})"]:
                with self.subTest(expr=expr), self.assertRaisesRegex(SourceError, message) as caught:
                    self.check("x := " + expr)
                self.assertEqual(caught.exception.span.text, span or expr)

    def test_reordered_type_error_highlights_value(self):
        for expr in ['pair[int, string](second: 8, first: 1)', 'Pair[int, string]{second: 8, first: 1}']:
            with self.subTest(expr=expr), self.assertRaisesRegex(SourceError, "Expected string, got int") as caught:
                self.check("x := " + expr)
            self.assertEqual(caught.exception.span.text, "8")

    def test_this_cannot_be_passed(self):
        with self.assertRaisesRegex(SourceError, "has no argument 'this'"):
            self.check("p := P{}\np.run(this: p)", "class P { run() {} }")

    def test_empty_and_all_positional(self):
        self.check('zero()\nx := Empty{}\ny := pair(1, "a")\nz := Pair{1, "a"}',
                   PAIR + "function zero() {} class Empty {}")

    def test_ambiguous_declarations_point_to_second_name(self):
        for source in [
            "function f(a int, a string) {}",
            "class C { a int\na string }",
            "class C { f(a int, a string) {} }",
            "interface I { f(a int, a string) }",
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(SourceError, "Duplicate") as caught:
                parse(source)
            self.assertEqual(caught.exception.span.text, "a string")

    def test_interface_and_class_reserve_this(self):
        for source in ["interface I { run(this int) }", "class P { run(this int) {} }"]:
            with self.subTest(source=source), self.assertRaisesRegex(SourceError, "implicit 'this'"):
                parse(source)
        self.check("run(this: 1)", "function run(this int) {}")
