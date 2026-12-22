import unittest

import generic_ir as g
from ast_nodes import INT, STRING, BOOL, ClassType, GenericParameter, PointerType, UnionType
from compiler_tools import resolve_type_reference
from parser import parse
from type_checker import check_program


class GenericIRTests(unittest.TestCase):
    def setUp(self):
        program = parse("""
            interface any {}
            class Box[T: any] {
                item1 T
                item2 T
            }
            function second[T: any](box pointer[Box[T]]) T { return box.item2 }
        """)
        check_program(program)
        fn = program.get_declaration("second")
        self.t = resolve_type_reference(fn, fn.return_type)
        box = g.Value("box", resolve_type_reference(fn, fn.parameters[0].type))
        address = g.Value("addr", PointerType(self.t))
        item = g.Value("item", self.t)
        body = g.Block("entry", (
            g.FieldAddress(address, box, 1),
            g.Load(item, address),
        ), g.Return(item))
        self.template = g.Function("second", (box,), self.t, (body,), (self.t,))

    def test_field_specializations(self):
        for arg in (INT, STRING):
            fn = g.specialize(self.template, (arg,))
            field, load = fn.blocks[0].instructions
            self.assertIs(field.base, fn.parameters[0])
            self.assertIsInstance(field.base.type.pointsTo, ClassType)
            self.assertEqual(field.base.type.pointsTo.arguments, [arg])
            self.assertEqual(field.index, 1)
            self.assertEqual(field.result.type, PointerType(arg))
            self.assertIs(load.address, field.result)
            self.assertIs(load.result, fn.blocks[0].terminator.value)
            self.assertIs(fn.return_type, arg)
        self.assertIs(self.template.return_type, self.t)
        self.assertIs(self.template.parameters[0].type.pointsTo.arguments[0], self.t)

    def test_generic_add_keeps_operands_distinct_and_reuses_concrete_code(self):
        a = g.Value("x", self.t)
        b = g.Value("x", self.t)
        result = g.Value("sum", self.t)
        constant = g.Constant(g.Value("one", INT), 1)
        block = g.Block("entry", (constant, g.Binary(result, "+", a, b)), g.Return(result))
        fn = g.Function("add", (a, b), self.t, (block,), (self.t,))
        for arg in (INT, STRING):
            instance = g.specialize(fn, (arg,))
            unchanged, add = instance.blocks[0].instructions
            self.assertIs(unchanged, constant)
            self.assertIsNot(add.left, add.right)
            self.assertIs(add.result.type, arg)

    def test_nested_call_and_union(self):
        x = g.Value("x", self.t)
        y = g.Value("y", self.t)
        z = g.Value("z", UnionType([self.t, BOOL]))
        call = g.Call(y, "identity", (x,), (self.t,))
        block = g.Block("entry", (call, g.UnionConvert(z, y)), g.Return(z))
        fn = g.Function("wrap", (x,), z.type, (block,), (self.t,))
        arg = UnionType([INT, STRING])
        instance = g.specialize(fn, (arg,))
        invoke, widen = instance.blocks[0].instructions
        self.assertEqual(invoke.type_arguments, (arg,))
        self.assertIs(invoke.result, widen.value)
        self.assertEqual(instance.return_type.members, [INT, STRING, BOOL])

    def test_missing_or_unresolved_arguments(self):
        for args in [(), (INT, STRING), (PointerType(self.t),)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                g.specialize(self.template, args)

    def test_same_named_parameter_from_another_scope(self):
        other = GenericParameter("T", self.t.constraint)
        fn = g.Function("bad", (), other, (), (self.t,))
        with self.assertRaisesRegex(ValueError, "Unbound"):
            g.specialize(fn, (INT,))

    def test_llvm_field_access(self):
        # Small backend example. Only the specialized IR reaches the builder.
        from llvmlite import binding, ir

        module = ir.Module()
        i64 = ir.IntType(64)
        string = ir.LiteralStructType([ir.PointerType(), i64])
        for arg, element in [(INT, i64), (STRING, string)]:
            fn = g.specialize(self.template, (arg,))
            block, = fn.blocks
            field, load = block.instructions
            layout = ir.LiteralStructType([element, element])
            signature = ir.FunctionType(element, [ir.PointerType()])
            llvm_fn = ir.Function(module, signature, name=f"{fn.name}.{arg.name}")
            builder = ir.IRBuilder(llvm_fn.append_basic_block(block.label))
            values = {fn.parameters[0]: llvm_fn.args[0]}
            indices = [ir.Constant(ir.IntType(32), i) for i in (0, field.index)]
            values[field.result] = builder.gep(
                values[field.base], indices, source_etype=layout)
            values[load.result] = builder.load(values[load.address], typ=element)
            builder.ret(values[block.terminator.value])
        binding.parse_assembly(str(module)).verify()
