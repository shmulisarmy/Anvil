import unittest

from diagnostics import SourceError
from parser import parse
from type_checker import check_program


class TypeCheckerTests(unittest.TestCase):
    def test_temporary_receivers(self):
        declarations = """
            class Car {
                speed int
                stop() { this.speed = 0 }
            }
            class Person { car Car }
            function make() Person { return Person{Car{1}} }
        """
        for body in [
            "x := make().car.speed",
            "make().car.speed = 2",
            "x := Car{1}.speed",
            "n := 1\nx := Car{n}.speed",
            "Car{1}.stop()",
            "make().car.stop()",
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, "temporary"):
                check_program(parse(declarations + "function main() {\n" + body + "\n}"))

    def test_generic_value_and_pointer_receivers(self):
        declarations = """
            class Car {
                speed int
                stop() { this.speed = 0 }
            }
            type Ref = pointer[Car]
            function identity[T: any](x T) T { return x }
            function borrow(c Ref) Ref { return c }
            function main() {
                c := Car{1}
                copy := identity(c)
                copy.speed = 2
                identity(&c).speed = copy.speed
                speed := &borrow(&c).speed
                borrow(&c).stop()
                value := (*identity(&c)).speed
        """
        check_program(parse(declarations + "}"))
        for body in ["x := identity(c).speed", "identity(c).stop()"]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, "temporary"):
                check_program(parse(declarations + body + "\n}"))

    def test_while_scope(self):
        self.check("""
            i := 0
            while i < 10 {
                i = i + 1
                while i < 5 { i = i + 1 }
                label := "local"
            }
            result int = i
        """)
        with self.assertRaisesRegex(SourceError, "Unknown name 'label'"):
            self.check('while 1 < 2 { label := "local" }\nx := label')

    def test_while_diagnostics(self):
        for body, text in [
            ("while 42 {}", "42"),
            ('while 1 < 2 { x int = "bad" }', '"bad"'),
        ]:
            with self.subTest(body=body), self.assertRaises(SourceError) as caught:
                self.check(body)
            self.assertEqual(caught.exception.span.text, text)

    def test_while_return_inference(self):
        program = parse("""
            function f(n int) {
                while n > 0 {
                    result := n + 1
                    if n == 1 { return result }
                    n = n - 1
                }
                return f(n + 1)
            }
        """)
        check_program(program)
        self.assertEqual(program.get_declaration("f").return_type.name, "int")

    def test_branch_scopes(self):
        self.check("""
            x := 1
            if x > 0 { x := "local" }
            else if x == 0 { x := Person{"Alex"} }
            else { y int = x }
            z int = x
        """)
        for body in [
            "if 1 == 1 { x := 1 } else if x == 1 {}",
            "if 1 == 1 {} else if 2 == 2 { x := 1 } else { y := x }",
            "if 1 == 1 {} else { x := 1 }\ny := x",
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, "Unknown name 'x'"):
                self.check(body)

    def test_recursive_inference_from_later_branches(self):
        program = parse("""
            function f(n int) {
                if n > 0 { return f(n - 1) }
                else if n == 0 {
                    x := 1
                    return x
                } else { return f(0) }
            }
            function g(n int) {
                x := 1
                y := x
                if n > 0 { return g(n - 1) }
                else {
                    x := "inner"
                    return y
                }
            }
        """)
        check_program(program)
        for name in ["f", "g"]:
            self.assertEqual(program.get_declaration(name).return_type.name, "int")

    def test_branch_diagnostics(self):
        for source, text in [
            ("if b {} else if 123 {}", "123"),
            ('if b { return 1 } else if b { return "bad" } else { return 2 }', '"bad"'),
            ('if b { return 1 } else { return "bad" }', '"bad"'),
        ]:
            with self.subTest(source=source), self.assertRaises(SourceError) as caught:
                check_program(parse("function f(b bool) { " + source + " }"))
            self.assertEqual(caught.exception.span.text, text)

    def test_nested_return_paths(self):
        check_program(parse("""
            function f(b bool) int {
                if b { if b { return 1 } else { return 2 } }
                else if b { return 3 }
                else { return 4 }
            }
            function g(b bool) int {
                if b {} else if b { return 1 } else {}
                return 2
            }
        """))

    def test_address_of_rejects_temporary_values(self):
        for expr in ["&1", "&(1 + 2)", '&"abc"', "&add(1, 2)", '&Person{"Alex"}.name']:
            with self.subTest(expr=expr), self.assertRaisesRegex(SourceError, "Cannot take address") as caught:
                self.check("p := " + expr)
            self.assertEqual(caught.exception.span.text, expr)
        with self.assertRaisesRegex(SourceError, "Cannot take address"):
            self.check("x := *&1")

    def test_address_of_storage(self):
        self.check("""
            a := 1
            p pointer[int] = &a
            q pointer[int] = &*p
            person := Person{"Alex"}
            name pointer[string] = &person.name
        """)

    def test_union_widening(self):
        check_program(parse("""
            class Person {}
            type Small = union[int, string]
            type Large = union[Person, Small]
            function widen(a Small) Large {
                b union[string, int, Person] = a
                c union[string, int] = a
                return a
            }
        """))

    def test_union_rejects_narrowing_and_partial_overlap(self):
        for source in ["union[int, string, Person]", "union[int, Person]"]:
            with self.subTest(source=source), self.assertRaisesRegex(SourceError, "Cannot assign") as caught:
                check_program(parse("class Person {} function f(a " + source + ") { b union[int, string] = a }"))
            self.assertEqual(caught.exception.span.text, "a")

    def test_missing_return_paths(self):
        for source in [
            "function f() int {}",
            "function f(b bool) { while b { return 1 } }",
            "function f(b bool) int { if b { while b { return 1 } } else { return 2 } }",
            "function f(b bool) int { if b { return 1 } }",
            "function f(b bool) int { if b { return 1 } else if b { return 2 } }",
            "function f(b bool) { if b { return 1 } else if b {} else { return 2 } }",
            "function f(b bool) { if b { return 1 } else { if b { return 2 } } }",
            "function f(b bool) { if b { if b { return 1 } } }",
            "function f[T: any]() union[int, T] {}",
            "class C { f() string {} }",
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(SourceError, "Not all paths in 'f'"):
                check_program(parse(source))

    def test_return_paths_with_fallback_or_no_body_required(self):
        check_program(parse("""
            function f(b bool) { if b { return 1 }
                return 2 }
            function empty() void {}
            function implicit() {}
            function builtin() int { !!Builtin }
        """))

    def test_collect_missing_returns(self):
        errors = []
        check_program(parse("function f() int {} function g() string {}"), errors)
        self.assertEqual([error.span.text for error in errors], ["int", "string"])

    def check(self, body):
        check_program(parse("""
            class Person { name string }
            class Box[T: any] { item T }
            function add(a int, b int) int { return a + b }
            interface Addable { __add__(other Self) Self }
            function plus[T: Addable](a T, b T) T { return a + b }
            function unwrap[T: any](x Box[T]) T { return x.item }
            function main() void {
        """ + body + "\n}"))

    def test_valid(self):
        self.check("""
            x := plus(1, 2)
            x = add(1, plus[int](3, 4))
            p := Person{name: "Alex"}
            p.name = plus("a", "b")
            if x > 1 && x != 2 { x = unwrap(Box[int]{item: 3}) }
        """)

    def test_generic_field_error_highlights_value(self):
        with self.assertRaises(SourceError) as caught:
            self.check("b := Box[Person]{item: 1}")
        self.assertEqual(caught.exception.msg, "Expected Person, got int for field 'item'")
        self.assertEqual(caught.exception.span.text, "1")

    def test_field_count_error_highlights_nested_literal(self):
        for literal, count in [('Person{}', 0), ('Person{"Alex", "Sam"}', 2)]:
            with self.subTest(literal=literal):
                with self.assertRaises(SourceError) as caught:
                    self.check(f"b := Box[Person]{{item: {literal}}}")
                self.assertEqual(caught.exception.msg, f"Expected 1 field initializer for 'Person', got {count}")
                self.assertEqual(caught.exception.span.text, literal)

    def test_nested_generic_call(self):
        check_program(parse("""
            interface Addable { __add__(other Self) Self }
            function plus[T: Addable](x T, y T) T { return x + y }
            function wrap[U: Addable](a U) U { return plus(a, a) }
            function main() void {
                x int = wrap(1)
                y string = wrap("a")
            }
        """))

    def test_invalid(self):
        for body, message in [
            ('x int = 0\nx = "a"', 'Expected int, got string'),
            ('p := Person{name: "Alex"}\np.name = 1', 'Expected string, got int'),
            ('x := 1 + "s"', 'Expected int, got string'),
            ('if 1 == missing {}', 'Unknown name'),
            ('x := 1 && 2', 'bool'),
            ('x := "x" * "y"', 'operator'),
            ('add(1)', 'Expected 2 arguments'),
            ('add(1, 2, 3)', 'Expected 2 arguments'),
            ('x := add(1, "a")', 'Expected int, got string'),
            ('x := plus(1, "a")', 'Expected int, got string'),
            ('x := plus[int]("a", 1)', 'Expected int, got string'),
            ('x := plus(Person{name: "Alex"}, Person{name: "Sam"})', 'does not satisfy Addable'),
            ('x := unwrap[int](Box[string]{item: "x"})', 'Expected Box'),
            ('x := Person{name: add(1)}', 'Expected 2 arguments'),
            ('if add(1) == 3 {}', 'Expected 2 arguments'),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, message):
                self.check(body)

    def test_builtin_signature(self):
        program = parse("""
            function main() { print("hi") }
            function print[T: any](item: T) { !!Builtin }
            function identity[T: any](x T) T { !!Builtin }
            function f() int { return identity(1) }
        """)
        check_program(program)
        main, printer, identity, _ = program.declarations
        self.assertFalse(main.is_builtin)
        self.assertTrue(printer.is_builtin)
        self.assertEqual(printer.return_type.name, "void")
        self.assertEqual(main.body.statements[0].expression.type_arguments[0].name, "string")
        self.assertEqual(identity.return_type.name, "T")

    def test_builtin_argument_errors(self):
        for call in ('print()', 'print[int]("hi")'):
            with self.subTest(call=call), self.assertRaises(SourceError):
                check_program(parse('function print[T: any](item: T) { !!Builtin } function main() { ' + call + ' }'))

    def test_builtin_requires_standalone_body(self):
        with self.assertRaises(SourceError):
            parse("function f() { !!Builtin\nreturn 1 }")

    def test_method_receiver_and_generic_parameters(self):
        program = parse("""
            class Box[T: any] {
                item T
                display() { x T = this.item }
                convert[U: any, V: any](a: U, b: V) U { return a }
            }
        """)
        check_program(program)
        box, = program.declarations
        display, convert = box.methods
        self.assertIs(display.parent_scope, box)
        self.assertEqual(display.generic_parameters, ["T"])
        self.assertEqual(convert.generic_parameters, ["T", "U", "V"])
        self.assertEqual(box.generic_parameters, ["T"])
        self.assertEqual([p.name for p in convert.parameters], ["this", "a", "b"])
        receiver, = display.parameters
        self.assertEqual(receiver.name, "this")
        self.assertEqual(receiver.type.name, "pointer")
        instance, = receiver.type.arguments
        self.assertEqual(instance.name, "Box")
        self.assertEqual([t.name for t in instance.arguments], ["T"])
        self.assertEqual(convert.generic_paths, {"T": [(0, 0, 0)], "U": [(1,)], "V": [(2,)]})

    def test_non_generic_method(self):
        program = parse("class Person { speak(to_say: string) {} }")
        speak, = program.declarations[0].methods
        self.assertEqual(speak.generic_parameters, [])
        self.assertEqual([p.name for p in speak.parameters], ["this", "to_say"])
        self.assertEqual(speak.parameters[0].type.arguments[0].name, "Person")
