import unittest

from ast_nodes import INT, STRING, ClassType, PointerType, TypeRef, UnionType
from compile import expand_type
from compiler_tools import resolve_type_reference
from diagnostics import SourceError
from parser import parse
from type_checker import check_program


class TypeResolutionTests(unittest.TestCase):
    def test_field_access_through_aliases_preserves_field_type(self):
        program = parse("""
            class Box[T: any] { item T }
            type Number = int
            type B = Box[Number]
            type Ptr = pointer[B]
            function get(p Ptr) Ptr { return p }
            function main() {
                b B
                x := b.item
                p Ptr = &b
                p.item = 1
                y := get(p).item
                z := &get(p).item
            }
        """)
        check_program(program)
        _, x, _, _, y, z = program.get_declaration("main").body.statements
        self.assertEqual(x.type, TypeRef("Number"))
        self.assertEqual(y.type, TypeRef("Number"))
        self.assertEqual(z.type, TypeRef("pointer", [TypeRef("Number")]))

    def test_expand_stops_at_first_arguments(self):
        program = parse("""
            class Person {}
            class Box[T: any] { item T }
            type Purse = Person
            type Peto = Box[Purse]
            type P = Peto
            type Number = int
        """)
        self.assertEqual(expand_type(program, TypeRef("P")), TypeRef("Box", [TypeRef("Purse")]))
        self.assertEqual(expand_type(program, TypeRef("Purse")), TypeRef("Person"))
        self.assertEqual(expand_type(program, TypeRef("Number")), TypeRef("int"))

    def test_inference_expands_only_as_far_as_the_path(self):
        program = parse("""
            class Box[T: any] { item T }
            type Number = int
            type Inner = Box[Number]
            type Outer = Box[Inner]
            function direct[T: any](x T) {}
            function one[T: any](x Box[T]) {}
            function two[T: any](x Box[Box[T]]) {}
            function main() {
                x Outer
                direct(x)
                one(x)
                two(x)
            }
        """)
        check_program(program)
        statements = program.get_declaration("main").body.statements
        inferred = [s.expression.type_arguments[0].name for s in statements[1:]]
        self.assertEqual(inferred, ["Outer", "Inner", "Number"])

    def test_expand_detects_alias_cycle(self):
        program = parse("type A = B\ntype B = A")
        with self.assertRaisesRegex(SourceError, "Circular type alias"):
            expand_type(program, TypeRef("A"))

    def test_alias_chain_flattens_nested_unions(self):
        program = parse("""
            type Number = int
            type Inner = union[Number, pointer[Number]]
            type Outer = union[string, Inner]
            type Result = Outer
        """)
        self.assertEqual(resolve_type_reference(program, TypeRef("Result")),
                         UnionType([STRING, INT, PointerType(INT)]))

    def test_alias_preserves_target_arguments_and_declaration_scope(self):
        program = parse("""
            class List[T: any] {}
            type Number = int
            type Vector = List[Number]
            function use[Number: any]() {}
        """)
        scope = program.get_declaration("use").body
        self.assertEqual(resolve_type_reference(scope, TypeRef("Vector")),
                         ClassType(program.get_declaration("List"), [INT]))
