import unittest

from ast_nodes import (
    Binary, Block, Call, ClassDecl, CompositeLiteral, Dereference, FieldAccess, FunctionDecl, Identifier, Integer, MethodSignature, NamedArgument,
    Program, String, TypedName, TypeRef, VarDecl,
)
from generate_ir import generate_expression_ir
from parser import parse
import generic_ir as ir


class GenerateExpressionIRTests(unittest.TestCase):
    def setUp(self):
        self.int_type = TypeRef("int")
        self.scope = Program([
            ClassDecl("Label", {}, [
                TypedName("text", TypeRef("string")),
                TypedName("count", self.int_type),
            ]),
            ClassDecl("Wrapper", {"T": TypeRef("any")}, [
                TypedName("item", TypeRef("T")),
            ]),
        ])

    def test_constants_return_instruction_lists(self):
        for expr in (Integer(7), String("hello")):
            with self.subTest(expr=expr):
                self.assertEqual(generate_expression_ir(self.scope, expr, TypeRef("int" if isinstance(expr, Integer) else "string")),
                                 [ir.LoadConstant(expr.value)])

    def test_nested_literal_emits_fields_in_declaration_order(self):
        label = CompositeLiteral(TypeRef("Label"), [
            NamedArgument("count", Binary(Integer(9), "-", Integer(4))),
            NamedArgument("text", String("apples")),
        ])
        wrapper = CompositeLiteral(TypeRef("Wrapper"), [label])
        self.assertEqual(generate_expression_ir(self.scope, wrapper, TypeRef("Wrapper", [TypeRef("Label")])), [
            ir.LoadConstant("apples"),
            ir.LoadConstant(9),
            ir.LoadConstant(4),
            ir.BinaryOperation("-", self.int_type, self.int_type),
        ])
        self.assertEqual(wrapper.type.arguments, [TypeRef("Label")])

    def test_binary_keeps_generic_local_types(self):
        t = TypeRef("T")
        scope = parse("""
            interface Addable { __add__(other Self) Self }
            function add[T: Addable](a T, b T) T { return a + b }
        """).get_declaration("add").body
        expr = Binary(Identifier("a"), "+", Identifier("b"))
        self.assertEqual(generate_expression_ir(scope, expr, t), [
            ir.placeLocalVariableAbsolutePointerOnStack(0),
            ir.DereferenceInstruction(t),
            ir.placeLocalVariableAbsolutePointerOnStack(1),
            ir.DereferenceInstruction(t),
            ir.BinaryOperation("+", t, t),
        ])

    def test_nested_binary_evaluates_left_before_right(self):
        expr = Binary(Integer(12), "/", Binary(Integer(4), "-", Integer(2)))
        self.assertEqual(generate_expression_ir(self.scope, expr, self.int_type), [
            ir.LoadConstant(12), ir.LoadConstant(4), ir.LoadConstant(2),
            ir.BinaryOperation("-", self.int_type, self.int_type),
            ir.BinaryOperation("/", self.int_type, self.int_type),
        ])

    def test_logical_operators_keep_right_side_conditional(self):
        for op in ("&&", "||"):
            with self.subTest(op=op):
                expr = Binary(Binary(Integer(1), "<", Integer(2)), op,
                              Binary(String("a"), "!=", String("b")))
                code = generate_expression_ir(self.scope, expr, TypeRef("bool"))
                alternate, done = [i for i in code if isinstance(i, ir.Label)]
                self.assertIsNot(alternate, done)
                right = [
                    ir.LoadConstant("a"), ir.LoadConstant("b"),
                    ir.BinaryOperation("!=", TypeRef("string"), TypeRef("string")),
                ]
                on_true = right if op == "&&" else [ir.LoadConstant(1)]
                on_false = [ir.LoadConstant(0)] if op == "&&" else right
                self.assertEqual(code, [
                    ir.LoadConstant(1), ir.LoadConstant(2),
                    ir.BinaryOperation("<", self.int_type, self.int_type),
                    ir.JumpIfZero(alternate),
                    *on_true,
                    ir.Jump(done),
                    alternate,
                    *on_false,
                    done,
                ])

    def test_chained_fields_keep_one_final_load_for_value_and_pointer_receivers(self):
        label = TypeRef("Label")
        wrapper = TypeRef("Wrapper", [label])
        pointer = TypeRef("pointer", [wrapper])
        for receiver in (wrapper, pointer):
            with self.subTest(receiver=receiver):
                scope = Block([VarDecl("w", receiver, None, local_id=1)])
                fn = FunctionDecl("read", {}, [], self.int_type, scope)
                fn.parent_scope = self.scope
                expr = FieldAccess(FieldAccess(Identifier("w"), "item"), "count")
                expected = [ir.placeLocalVariableAbsolutePointerOnStack(1)]
                if receiver == pointer:
                    expected.append(ir.DereferenceInstruction(pointer))
                expected.extend([
                    ir.AddOffset(ir.FieldOffset(wrapper, "item"), label),
                    ir.AddOffset(ir.FieldOffset(label, "count"), self.int_type),
                    ir.DereferenceInstruction(self.int_type),
                ])
                self.assertEqual(generate_expression_ir(scope, expr, self.int_type), expected)

    def test_generic_call_orders_named_values_and_types_together(self):
        string = TypeRef("string")
        fn = FunctionDecl("choose", {"T": TypeRef("any")}, [
            TypedName("value", TypeRef("T")), TypedName("label", string),
        ], TypeRef("T"), Block([]))
        call = Call(Identifier("choose"), [
            NamedArgument("label", String("count")), NamedArgument("value", Integer(3)),
        ])
        types = [self.int_type, string]
        self.assertEqual(generate_expression_ir(Program([fn]), call, self.int_type), [
            ir.LoadConstant(3), ir.LoadConstant("count"),
            ir.PushFunctionReference(fn, (self.int_type,)),
            ir.CallFunctionWithParamStacSize(types),
        ])

    def test_method_combines_receiver_and_inferred_type_arguments(self):
        any_type = TypeRef("any")
        method = FunctionDecl("show", {"T": any_type, "V": any_type}, [
            TypedName("this", TypeRef("Box", [TypeRef("T")])),
            TypedName("value", TypeRef("V")),
        ], None, Block([]))
        cls = ClassDecl("Box", {"T": any_type}, [], methods=[method])
        u = TypeRef("U")
        box = TypeRef("Box", [u])
        pointer = TypeRef("pointer", [box])
        for receiver in (box, pointer):
            with self.subTest(receiver=receiver):
                scope = Block([VarDecl("b", receiver, None, local_id=4)])
                caller = FunctionDecl("read", {"U": any_type}, [], None, scope)
                Program([cls, caller])
                call = Call(FieldAccess(Identifier("b"), "show"), [Integer(8)])
                types = [box, self.int_type]
                expected = [ir.placeLocalVariableAbsolutePointerOnStack(4)]
                if receiver == pointer:
                    expected.append(ir.DereferenceInstruction(pointer))
                expected.extend([
                    ir.DereferenceInstruction(box), ir.LoadConstant(8),
                    ir.PushFunctionReference(method, (u, self.int_type)),
                    ir.CallFunctionWithParamStacSize(types),
                ])
                self.assertEqual(generate_expression_ir(scope, call, TypeRef("void")), expected)
                self.assertEqual(call.type_arguments, [self.int_type])

    def test_signature_call_keeps_receiver_once(self):
        call = Call(FieldAccess(Integer(7), "__add__"), [Integer(2)])
        signature = MethodSignature("__add__", [TypedName("other", self.int_type)], self.int_type)
        types = [self.int_type, self.int_type]
        self.assertEqual(generate_expression_ir(self.scope, call, self.int_type), [
            ir.LoadConstant(7), ir.LoadConstant(2),
            ir.PushMethodReference(signature, (), self.int_type),
            ir.CallFunctionWithParamStacSize(types),
        ])

    def test_explicit_type_argument_and_dereferenced_argument(self):
        t = TypeRef("T")
        fn = FunctionDecl("identity", {"T": TypeRef("any")}, [TypedName("x", t)], t, Block([]))
        pointer = TypeRef("pointer", [self.int_type])
        scope = Block([VarDecl("p", pointer, None, local_id=0)])
        Program([fn, FunctionDecl("caller", {}, [], None, scope)])
        call = Call(Identifier("identity"), [Dereference(Identifier("p"))], [self.int_type])
        self.assertEqual(generate_expression_ir(scope, call, self.int_type), [
            ir.placeLocalVariableAbsolutePointerOnStack(0),
            ir.DereferenceInstruction(pointer), ir.DereferenceInstruction(self.int_type),
            ir.PushFunctionReference(fn, (self.int_type,)),
            ir.CallFunctionWithParamStacSize([self.int_type]),
        ])
