import unittest
from unittest.mock import patch

import type_checker
from ast_nodes import GenericParameter, TypeRef
from compiler_tools import resolve_type_reference
from diagnostics import SourceError
from parser import parse
from type_checker import check_program


ADD = """
interface Addable { __add__(other Self) Self }
function add[T: Addable](a T, b T) T { return a + b }
"""


class InterfaceTests(unittest.TestCase):
    def test_alias_preserves_inferred_type_in_either_argument_order(self):
        program = parse(ADD + """
            class Person { __add__(other Person) Person { return other } }
            type P = Person
            type Q = P
            function main() {
                p Q
                x := add(p, Person{})
                y := add(Person{}, p)
                z := p + p
            }
        """)
        check_program(program)
        _, x, y, z = program.get_declaration("main").body.statements
        self.assertEqual([x.type.name, y.type.name, z.type.name], ["Q", "Person", "Q"])

    def test_alias_method_receivers(self):
        check_program(parse(ADD + """
            class Person { speak() {} }
            type P = Person
            type Ptr = pointer[P]
            type Number = int
            function main() {
                p P
                p.speak()
                q Ptr
                q.speak()
                n Number
                x int = add(n, 1)
            }
        """))

    def test_interface_return_requires_exact_type_even_through_alias(self):
        with self.assertRaisesRegex(SourceError, "P does not satisfy Reader"):
            check_program(parse("""
                interface Reader { read() union[int, string] }
                class Person { read() int { return 1 } }
                type P = Person
                function use[T: Reader](x T) {}
                function main() {
                    p P
                    use(p)
                }
            """))

    def test_generic_parameter_identity_belongs_to_declaration(self):
        program = parse("""
            function first[T: any](a T) T { return a }
            function second[T: any](a T) T { return a }
            class Box[T: any] {
                item T
                read() T { return this.item }
            }
        """)
        first, second, box = program.declarations
        parameter = resolve_type_reference(first.body, first.parameters[0].type)
        self.assertIsInstance(parameter, GenericParameter)
        self.assertIs(parameter, resolve_type_reference(first.body, first.return_type))
        self.assertNotEqual(parameter, resolve_type_reference(second.body, second.return_type))
        method = box.methods[0]
        self.assertIs(resolve_type_reference(box, box.fields[0].type),
                      resolve_type_reference(method.body, method.return_type))
        check_program(program)

    def test_comparison_requires_same_self_type(self):
        with self.assertRaisesRegex(SourceError, "Expected T1, got T2") as caught:
            check_program(parse("""
                interface Comparable { __eq__(other Self) bool }
                function compare[T1: Comparable, T2: Comparable](a T1, b T2) {
                    return a == b
                }
            """))
        self.assertEqual(caught.exception.span.text, "b")

    def test_explicit_constraints_required(self):
        for source in ["class Box[T] {}", "function f[T]() {}", "class C { m[T]() {} }"]:
            with self.subTest(source=source), self.assertRaisesRegex(SourceError, "T: any"):
                parse(source)
        for bound in ["Missing", "Person", "int"]:
            with self.subTest(bound=bound), self.assertRaisesRegex(SourceError, "Expected an interface"):
                check_program(parse(f"class Person {{}} function f[T: {bound}]() {{}}"))

    def test_structural_self_and_omitted_return(self):
        program = parse("""
            interface Speaker {
                speak(other Self)
                name() string
            }
            function introduce[T: Speaker](a T, b T) {
                a.speak(b)
                return b.name()
            }
            function main() { x string = introduce(Person{}, Person{}) }
            class Person {
                speak(friend Person) {}
                name() { return "Alex" }
            }
        """)
        check_program(program)
        self.assertEqual(program.get_declaration("Speaker").methods[0].return_type, TypeRef("void"))
        self.assertEqual(program.get_declaration("introduce").return_type, TypeRef("string"))

    def test_bad_implementation_reports_call(self):
        for method in ["", "speak() {}", "speak(p int) {}", "speak(p P) int { return 1 }"]:
            with self.subTest(method=method), self.assertRaises(SourceError) as caught:
                check_program(parse("""
                    interface Speaker { speak(other Self) }
                    function talk[T: Speaker](a T) { a.speak(a) }
                    function main() { talk(P{}) }
                """ + "class P { " + method + " }"))
            self.assertIn("P does not satisfy Speaker: expected speak(P) void", caught.exception.msg)
            self.assertEqual(caught.exception.span.text, "talk(P{})")

    def test_unused_wrapper_cannot_silently_gain_constraints(self):
        with self.assertRaises(SourceError) as caught:
            check_program(parse(ADD + "function wrap[U: any](x U) U { return add(x, x) }"))
        self.assertEqual(caught.exception.span.text, "add(x, x)")
        self.assertIn("U does not satisfy Addable", caught.exception.msg)

    def test_any_does_not_guarantee_operations(self):
        for expr in ["a + a", "a == a", "a.speak(a)"]:
            with self.subTest(expr=expr), self.assertRaisesRegex(SourceError, "operator|no method"):
                check_program(parse(f"function unused[T: any](a T) {{ {expr} }}"))

    def test_operator_signatures(self):
        for method in ["__add__(x Self) int", "__gt__(x Self) Self", "__add__() Self"]:
            with self.subTest(method=method), self.assertRaises(SourceError):
                check_program(parse("interface Bad { " + method + " }"))
        with self.assertRaisesRegex(SourceError, "Expected __add__ to return P"):
            check_program(parse("class P { __add__(x P) int { return 1 } }"))

    def test_stronger_bound_and_class_operators(self):
        check_program(parse(ADD + """
            interface OrderedSum {
                __add__(other Self) Self
                __gt__(other Self) bool
            }
            class P {
                __add__(other P) P { return other }
                __gt__(other P) bool { return 2 > 1 }
            }
            function wrap[U: OrderedSum](a U) U {
                if a > a { return add(a, a) }
                return a
            }
            function main() {
                x int = wrap(1)
                y P = wrap(P{})
            }
        """))

    def test_generic_class_and_method_constraints(self):
        source = ADD + """
            class P {}
            class Box[V: Addable] {
                item V
                twice() V { return this.item + this.item }
                combine[U: Addable](x U) U { return add(x, x) }
            }
        """
        for body in ["b Box[P]", "b := Box[P]{P{}}", "b := Box{P{}}",
                     "b := Box{1}\nb.combine(P{})"]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, "does not satisfy Addable"):
                check_program(parse(source + "function main() { " + body + " }"))
        check_program(parse(source + 'function main() { b := Box{1}\nx int = b.twice()\ny string = b.combine("a") }'))

    def test_each_body_checked_once_even_with_recursion(self):
        program = parse(ADD + """
            function repeat[U: Addable](x U) U { return repeat(add(x, x)) }
            function main() {
                repeat(1)
                repeat("hello")
                add(1, 2)
            }
        """)
        with patch.object(type_checker, "check_block", wraps=type_checker.check_block) as check:
            check_program(program)
        self.assertEqual([call.args[0].parent_scope.name for call in check.call_args_list],
                         ["add", "repeat", "main"])

    def test_self_in_generic_class_and_interface(self):
        check_program(parse(ADD + """
            class Box[T: any] {
                item T
                __add__(other Self) Self { return Self{other.item} }
            }
            function main() { x Box[int] = add(Box{1}, Box{2}) }
        """))

    def test_recursive_return_requires_an_inferable_type(self):
        with self.assertRaisesRegex(SourceError, "declare it explicitly"):
            check_program(parse("function f[T: any](a T) { return f(a) }"))

    def test_any_is_empty(self):
        with self.assertRaisesRegex(SourceError, "must be empty"):
            check_program(parse("interface any { speak() }"))

    def test_type_parameter_cannot_use_a_same_named_class(self):
        for expr in ("x.field", "T{field: 1}"):
            with self.subTest(expr=expr), self.assertRaisesRegex(SourceError, "type parameter"):
                check_program(parse(f"""
                    class T {{ field int }}
                    function read[T: any](x T) {{ return {expr} }}
                    function main() {{ read(1) }}
                """))

    def test_self_is_specific_to_each_parameter(self):
        with self.assertRaisesRegex(SourceError, "Expected T, got U"):
            check_program(parse("""
                interface Speaker { speak(other Self) }
                function talk[T: Speaker, U: Speaker](a T, b U) { a.speak(b) }
            """))

    def test_generic_implementation_specializes_return_type(self):
        source = """
            interface Named { name() string }
            class Box[T: any] {
                item T
                name() T { return this.item }
            }
            function read[T: Named](x T) string { return x.name() }
        """
        check_program(parse(source + 'function main() { read(Box{"Alex"}) }'))
        with self.assertRaisesRegex(SourceError, r"Box\[int\] does not satisfy Named"):
            check_program(parse(source + "function main() { read(Box{1}) }"))
