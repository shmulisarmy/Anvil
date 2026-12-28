import unittest

import ast_nodes as ast
from parser import parse


class ParserTests(unittest.TestCase):
    def test_as_union_argument(self):
        source = "takes_union[union[Person, string]](p as union[Person, string])"
        statement, = parse("function f() { " + source + " }").declarations[0].body.statements
        call = statement.expression
        argument, = call.arguments
        self.assertEqual(argument, ast.As(ast.Identifier("p"), call.type_arguments[0]))
        self.assertEqual(argument.span.text, "p as union[Person, string]")

    def test_as_precedence(self):
        statement, = parse("function f() { p as T + *q as U }").declarations[0].body.statements
        self.assertEqual(statement.expression, ast.Binary(
            ast.As(ast.Identifier("p"), ast.TypeRef("T")), "+",
            ast.As(ast.Dereference(ast.Identifier("q")), ast.TypeRef("U")),
        ))

    def test_as_requires_type(self):
        with self.assertRaises(SyntaxError):
            parse("function f() { p as }")

    def test_while(self):
        loop = "while running { while i < 3 { i = i + 1 } }"
        body = parse("function f() { " + loop + "\nreturn }").declarations[0].body
        outer, fallback = body.statements
        self.assertIsInstance(outer, ast.While)
        self.assertEqual(outer.span.text, loop)
        self.assertEqual(outer.condition, ast.Identifier("running"))
        self.assertIs(outer.body.parent_scope, body)
        inner, = outer.body.statements
        self.assertIsInstance(inner, ast.While)
        self.assertIs(inner.body.parent_scope, outer.body)
        self.assertIsInstance(fallback, ast.Return)

    def test_invalid_while(self):
        for source in ["while {}", "while b", "while b {} else {}"]:
            with self.subTest(source=source), self.assertRaises(SyntaxError):
                parse("function f() { " + source + " }")

    def test_if_chain_scopes_and_span(self):
        chain = """if a { x := 1 } else if b { x := 2 }
            else if c { x := 3 }
            else { x := 4 }"""
        body = parse("function f() { " + chain + "\nreturn }").declarations[0].body
        statement, fallback = body.statements
        self.assertEqual(statement.span.text, chain)
        self.assertIsInstance(fallback, ast.Return)
        branches = list(statement.branches())
        self.assertEqual([c.name if c else None for c, _ in branches], ["a", "b", "c", None])
        for _, branch in branches:
            self.assertIs(branch.parent_scope, body)

    def test_invalid_else(self):
        for source in ["else {}", "if a {} else", "if a {} else if {}", "if a {} else {}\nelse {}"]:
            with self.subTest(source=source), self.assertRaises(SyntaxError):
                parse("function f() { " + source + " }")

    def test_type_aliases(self):
        program = parse("""type Number = int
type Vector = List[int]
type Truck[T] = List[T]
function main() {}""", "aliases.anvil")
        number, vector, truck, main = program.declarations
        integer = ast.TypeRef("int")
        t = ast.TypeRef("T")
        self.assertEqual(number, ast.TypeAlias(ast.TypeRef("Number"), integer))
        self.assertEqual(vector, ast.TypeAlias(ast.TypeRef("Vector"), ast.TypeRef("List", [integer])))
        self.assertEqual(truck, ast.TypeAlias(ast.TypeRef("Truck", [t]), ast.TypeRef("List", [t])))
        self.assertIs(program.get_declaration("Truck"), truck)
        self.assertIs(truck.parent_scope, program)
        self.assertEqual(truck.span.text, "type Truck[T] = List[T]")
        self.assertEqual(truck.starting.span.text, "Truck[T]")
        self.assertEqual(truck.resolvedTo.span.text, "List[T]")
        self.assertEqual(main.name, "main")

    def test_nested_alias_target(self):
        alias, = parse("type Result[T, E] = union[List[T], E]").declarations
        self.assertEqual([p.name for p in alias.starting.arguments], ["T", "E"])
        self.assertEqual(alias.resolvedTo, ast.TypeRef("union", [
            ast.TypeRef("List", [ast.TypeRef("T")]), ast.TypeRef("E")
        ]))

    def test_invalid_aliases(self):
        for source, token in [
            ("type Number int", "int"),
            ("type Number =", ""),
            ("type Bad[T, T] = T", "T"),
            ("type Bad[List[T]] = T", "List[T]"),
            ("type Bad[] = int", "]"),
        ]:
            with self.subTest(source=source), self.assertRaises(SyntaxError) as caught:
                parse(source)
            self.assertEqual(caught.exception.span.text, token)

    def test_omitted_return_type(self):
        from compile import get_expression_type

        program = parse("""
            class Person {
                name string
                age int
            }
            function get_person() { return Person{name: "Alex", age: 30} }
            function main() void { p := get_person() }
        """)
        _, person, main = program.declarations
        self.assertIsNone(person.return_type)
        self.assertEqual(main.return_type, ast.TypeRef("void"))
        call = main.body.statements[0].initializer
        self.assertEqual(get_expression_type(main.body, call), ast.TypeRef("Person", infered=True))

    def test_named_fields(self):
        function, = parse("""
            function f() void {
                b := Box[int]{item1: 1, item2: 2}
                if ready { return Person{name: "Alex", age: 30} }
            }
        """).declarations
        box, branch = function.body.statements
        self.assertEqual(box.initializer, ast.CompositeLiteral(
            ast.TypeRef("Box", [ast.TypeRef("int")]),
            [ast.FieldInitializer("item1", ast.Integer(1)), ast.FieldInitializer("item2", ast.Integer(2))]
        ))
        self.assertEqual(branch.condition, ast.Identifier("ready"))
        self.assertEqual(branch.body.statements[0].value, ast.CompositeLiteral(
            ast.TypeRef("Person"),
            [ast.FieldInitializer("name", ast.String("Alex")), ast.FieldInitializer("age", ast.Integer(30))]
        ))

    def test_binary_operators(self):
        for op in ("+", "-", "*", "/", "%", "<", "<=", ">", ">=", "==", "!=", "&&", "||"):
            with self.subTest(operator=op):
                function, = parse(f"function f() void {{ x = a{op}b }}").declarations
                assignment, = function.body.statements
                self.assertEqual(assignment.value, ast.Binary(ast.Identifier("a"), op, ast.Identifier("b")))

    def test_logical_precedence(self):
        function, = parse("function f() void { if a == b || c >= d && e != f {} }").declarations
        condition = function.body.statements[0].condition
        self.assertEqual(condition.operator, "||")
        self.assertEqual(condition.left.operator, "==")
        self.assertEqual(condition.right.operator, "&&")
        self.assertEqual(condition.right.left.operator, ">=")
        self.assertEqual(condition.right.right.operator, "!=")

    def test_assignments(self):
        function, = parse("""
            function main() void {
                b.item1 = 3
                x = b.item1
                *p = 10
            }
        """).declarations
        field = ast.FieldAccess(ast.Identifier("b"), "item1")
        self.assertEqual(function.body.statements, [
            ast.Assignment(field, ast.Integer(3)),
            ast.Assignment(ast.Identifier("x"), field),
            ast.Assignment(ast.Dereference(ast.Identifier("p")), ast.Integer(10)),
        ])

    def test_invalid_assignment_target(self):
        with self.assertRaisesRegex(SyntaxError, "assignment target"):
            parse("function main() void { a + b = 3 }")

    def test_generic_literal(self):
        function, = parse("""
            function main() void {
                l := List[int]{}
                l.append(1)
            }
        """).declarations
        declaration, append = function.body.statements
        literal = ast.CompositeLiteral(ast.TypeRef("List", [ast.TypeRef("int")]), [])
        self.assertEqual(declaration, ast.VarDecl("l", None, literal))
        self.assertEqual(append.expression.callee, ast.FieldAccess(ast.Identifier("l"), "append"))

    def test_declarations(self):
        box, identity = parse("""
            class Box[T: any] { item T }
            function identity[T: any](a T) T { return a }
        """).declarations
        t = ast.TypeRef("T")
        self.assertEqual(box, ast.ClassDecl("Box", {"T": ast.TypeRef("any")}, [ast.TypedName("item", t)]))
        self.assertEqual(identity, ast.FunctionDecl(
            "identity", {"T": ast.TypeRef("any")}, [ast.TypedName("a", t)], t,
            ast.Block([ast.Return(ast.Identifier("a"))])
        ))

    def test_calls_and_declarations(self):
        function, = parse("""
            function main() void {
                x Box[int]
                l := List[Box[int]]()
                l.append(x)
                f int = generic_add(1, 2)
                return
            }
        """).declarations
        integer = ast.TypeRef("int")
        box = ast.TypeRef("Box", [integer])
        self.assertEqual(function.body.statements, [
            ast.VarDecl("x", box, None),
            ast.VarDecl("l", None, ast.Call(ast.Identifier("List"), [], [box])),
            ast.ExpressionStmt(ast.Call(
                ast.FieldAccess(ast.Identifier("l"), "append"), [ast.Identifier("x")]
            )),
            ast.VarDecl("f", integer, ast.Call(
                ast.Identifier("generic_add"), [ast.Integer(1), ast.Integer(2)]
            )),
            ast.Return(None),
        ])

    def test_if_and_precedence(self):
        function, = parse("""
            function main() void {
                if 1 + 2 * 3 > 4 { print("hey there") }
            }
        """).declarations
        product = ast.Binary(ast.Integer(2), "*", ast.Integer(3))
        total = ast.Binary(ast.Integer(1), "+", product)
        call = ast.Call(ast.Identifier("print"), [ast.String("hey there")])
        self.assertEqual(function.body.statements, [
            ast.If(ast.Binary(total, ">", ast.Integer(4)), ast.Block([ast.ExpressionStmt(call)]))
        ])

    def test_error_location(self):
        with self.assertRaises(SyntaxError) as caught:
            parse("function main() void {\n  x := add(1, )\n}", "bad.anvil")
        error = caught.exception
        self.assertEqual((error.filename, error.lineno, error.offset), ("bad.anvil", 2, 15))
