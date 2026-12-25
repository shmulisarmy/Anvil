import unittest

from ast_nodes import (
    Assignment, Binary, Block, Call, ClassDecl, FieldAccess, If, TypedName, While, ExpressionStmt, FunctionDecl, Identifier, Integer, Program,
    Return, String, TypeRef, VarDecl,
)
from generate_ir import generate_block_ir, generate_statement_ir
import generic_ir as ir


class GenerateStatementIRTests(unittest.TestCase):
    def test_bare_return(self):
        self.assertEqual(generate_statement_ir(Program([]), Return(None)),
                         [ir.ReturnInstruction(None)])

    def test_return_keeps_value(self):
        body = Block([Return(Integer(7))])
        FunctionDecl("seven", {}, [], TypeRef("int"), body)
        self.assertEqual(generate_block_ir(body), [
            ir.LoadConstant(7), ir.ReturnInstruction(TypeRef("int")),
        ])

    def test_unused_value_is_discarded(self):
        stmt = ExpressionStmt(String("hello"))
        self.assertEqual(generate_statement_ir(Program([]), stmt), [
            ir.LoadConstant("hello"), ir.DiscardValue(TypeRef("string")),
        ])

    def test_void_call_has_nothing_to_discard(self):
        fn = FunctionDecl("run", {}, [], TypeRef("void"), Block([]))
        stmt = ExpressionStmt(Call(Identifier("run"), []))
        self.assertEqual(generate_statement_ir(Program([fn]), stmt), [
            ir.PushFunctionReference(fn, ()), ir.CallFunctionWithParamStacSize([]),
        ])

    def test_inferred_local_and_assignment(self):
        t = TypeRef("int")
        block = Block([
            VarDecl("x", None, Integer(3)),
            Assignment(Identifier("x"), Binary(Identifier("x"), "+", Integer(1))),
        ])
        FunctionDecl("update", {}, [], None, block)
        pointer = ir.placeLocalVariableAbsolutePointerOnStack(0)
        self.assertEqual(generate_block_ir(block), [
            ir.DeclareLocal(0, t), pointer, ir.LoadConstant(3), ir.Store(t, t),
            pointer, pointer, ir.DereferenceInstruction(t), ir.LoadConstant(1),
            ir.BinaryOperation("+", t, t), ir.Store(t, t),
        ])

    def test_store_to_generic_field_uses_address_and_resolved_type(self):
        t = TypeRef("int")
        box = TypeRef("Box", [t])
        cls = ClassDecl("Box", {"T": TypeRef("any")}, [TypedName("item", TypeRef("T"))])
        body = Block([Assignment(FieldAccess(Identifier("box"), "item"), Integer(4))])
        fn = FunctionDecl("set", {}, [TypedName("box", box)], None, body)
        Program([cls, fn])
        self.assertEqual(generate_block_ir(body), [
            ir.placeLocalVariableAbsolutePointerOnStack(0),
            ir.AddOffset(ir.FieldOffset(box, "item"), t),
            ir.LoadConstant(4), ir.Store(t, t),
        ])

    def test_loop_rechecks_condition_and_keeps_nested_targets_distinct(self):
        loop = While(Identifier("running"), Block([While(Identifier("running"), Block([]))]))
        body = Block([loop])
        boolean = TypeRef("bool")
        FunctionDecl("run", {}, [TypedName("running", boolean)], None, body)
        code = generate_block_ir(body)
        outer, inner, inner_end, outer_end = [x for x in code if isinstance(x, ir.Label)]
        self.assertEqual(len({outer, inner, inner_end, outer_end}), 4)
        test = [ir.placeLocalVariableAbsolutePointerOnStack(0), ir.DereferenceInstruction(boolean)]
        self.assertEqual(code, [
            outer, *test, ir.JumpIfZero(outer_end),
            inner, *test, ir.JumpIfZero(inner_end), ir.Jump(inner), inner_end,
            ir.Jump(outer), outer_end,
        ])

    def test_if_chain_skips_remaining_arms_and_uses_branch_scopes(self):
        t = TypeRef("int")
        def arm():
            return Block([VarDecl("x", t, None), ExpressionStmt(Identifier("x"))])
        stmt = If(Binary(Integer(1), "<", Integer(2)), arm(),
                  [(Binary(Integer(3), "<", Integer(4)), arm())], arm())
        body = Block([VarDecl("x", t, None, local_id=1), stmt, Return(Identifier("x"))])
        FunctionDecl("branches", {}, [], t, body)
        code = generate_block_ir(body)
        other, fallback, done = [x for x in code if isinstance(x, ir.Label)]
        self.assertEqual([x.target for x in code if isinstance(x, ir.JumpIfZero)], [other, fallback])
        self.assertEqual([x.target for x in code if isinstance(x, ir.Jump)], [done, done])
        self.assertEqual([x.local_id for x in code if isinstance(x, ir.DeclareLocal)], [1, 2, 3, 4])
        self.assertEqual([x.local_variable_id for x in code
                          if isinstance(x, ir.placeLocalVariableAbsolutePointerOnStack)], [2, 3, 4, 1])
        self.assertEqual(code[code.index(other) + 1], ir.LoadConstant(3))
        self.assertEqual(code[code.index(fallback) + 1], ir.DeclareLocal(4, t))
        self.assertEqual(code[code.index(done) + 1], ir.placeLocalVariableAbsolutePointerOnStack(1))

    def test_if_without_else_falls_through(self):
        t = TypeRef("int")
        stmt = If(Binary(Integer(1), "<", Integer(2)), Block([]))
        code = generate_statement_ir(Program([]), stmt)
        self.assertIsInstance(code[-1], ir.Label)
        self.assertEqual(code, [
            ir.LoadConstant(1), ir.LoadConstant(2), ir.BinaryOperation("<", t, t),
            ir.JumpIfZero(code[-1]), code[-1],
        ])

    def test_local_ids_are_lazy_stable_and_per_function(self):
        t = TypeRef("int")
        first = VarDecl("first", t, None)
        later = VarDecl("later", t, None)
        body = Block([first, later])
        fn = FunctionDecl("f", {}, [TypedName("a", t), TypedName("b", t)], None, body)
        self.assertEqual([p.local_id for p in fn.parameters], [0, 1])
        self.assertEqual(generate_statement_ir(body, first), [ir.DeclareLocal(2, t)])
        self.assertIsNone(later.local_id)
        self.assertEqual(fn.compilation_info.next_local_id, 3)
        expected = [ir.DeclareLocal(2, t), ir.DeclareLocal(3, t)]
        self.assertEqual(generate_block_ir(body), expected)
        self.assertEqual(generate_block_ir(body), expected)
        self.assertEqual(fn.compilation_info.next_local_id, 4)
        other = FunctionDecl("g", {}, [], None, Block([VarDecl("x", t, None)]))
        self.assertEqual(generate_block_ir(other.body), [ir.DeclareLocal(0, t)])
        self.assertEqual(fn.compilation_info.next_local_id, 4)
