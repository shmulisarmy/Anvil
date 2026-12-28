import unittest

from ast_nodes import Dereference, Identifier, Integer, TypeRef
from compile import get_expression_type, resolve_call
from diagnostics import SourceError
from parser import parse
from type_checker import check_program


class MethodCallTests(unittest.TestCase):
    def check(self, body):
        program = parse("""
            class List[T: any] {
                append[T: any](item T) { !!Builtin }
                map[U: any](item U) U { return item }
                first() T { !!Builtin }
                forward(item T) { this.append(item) }
            }
            function main() {
                l := List[int]{}
        """ + body + "\n}")
        check_program(program)
        return program.get_declaration("main").body

    def test_value_receiver(self):
        scope = self.check("l.append(1)")
        call = scope.statements[-1].expression
        resolved = resolve_call(scope, call)
        self.assertEqual(resolved.function.name, "append")
        self.assertTrue(resolved.function.is_builtin)
        self.assertEqual(resolved.arguments, [Identifier("l"), Integer(1)])
        self.assertEqual(resolved.type_arguments, [TypeRef("int")])
        self.assertEqual(call.arguments, [Integer(1)])
        self.assertEqual(resolve_call(scope, call), resolved)
        self.assertEqual(get_expression_type(scope, call), TypeRef("void"))

    def test_pointer_receiver(self):
        scope = self.check("p pointer[List[int]]\np.append(1)")
        call = scope.statements[-1].expression
        self.assertEqual(resolve_call(scope, call).arguments[0], Dereference(Identifier("p")))

    def test_generic_method(self):
        scope = self.check('x string = l.map("hi")\ny string = l.map[string]("hi")\nz int = l.first()')
        for statement in scope.statements[1:3]:
            call = statement.initializer
            self.assertEqual(resolve_call(scope, call).type_arguments, [TypeRef("int"), TypeRef("string")])
            self.assertEqual(get_expression_type(scope, call), TypeRef("string"))

    def test_errors(self):
        for body, message in [
            ('l.append("bad")', "Expected int, got string"),
            ('l.append()', "Expected 1 argument for append, got 0"),
            ('l.map[int]("hi")', "Expected int, got string"),
            ('l.unknown(1)', "has no method 'unknown'"),
            ('l.map[int, string](1)', "Expected 1 type argument"),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(SourceError, message):
                self.check(body)
