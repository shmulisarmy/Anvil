import unittest
from unittest.mock import patch

import generic_ir as ir
from ast_nodes import INT
from diagnostics import SourceError
from linker import BUILTINS, link
from vm import Vm
from tests.test_lower_ir import lower


class LinkerTests(unittest.TestCase):
    def test_function_starts_and_builtin_ids(self):
        functions = lower("""
            function leaf[T: any](x T) {
                !!Builtin
            }

            function relay(x int) {
                leaf(x)
            }

            function main() {
                relay(1)
            }
        """)
        main, relay, leaf = functions
        self.assertTrue(leaf.declaration.is_builtin)
        self.assertIsNotNone(leaf.function_id)
        original = [op for function in functions for op in function.sized_instructions]
        seen = []

        def handle_leaf(types, stack):
            seen.append((types, stack.pop()))

        with patch.dict(BUILTINS, {"leaf": handle_leaf}):
            linked = link(functions)
        self.assertIs(linked.builtins[leaf.function_id].handler, handle_leaf)
        vm = Vm(linked.instructions, 0, builtins=linked.builtins,
                frame_sizes_by_start=linked.frame_sizes_by_start)
        vm.run()
        self.assertEqual(seen, [((INT,), 1)])
        self.assertEqual(vm.stack, [])
        result, function_starts = linked.instructions, linked.function_starts
        self.assertEqual(len(result), len(original))
        refs = [(i, op) for i, op in enumerate(original) if isinstance(op, ir.PushFunctionReference)]
        self.assertEqual([op.function_id for _, op in refs], [relay.function_id, leaf.function_id])
        for (i, op), value in zip(refs, [len(main.sized_instructions), -(leaf.function_id + 1)]):
            self.assertIsInstance(result[i], ir.LoadConstant)
            self.assertEqual(result[i].value, value)
            self.assertEqual(result[i].span, op.span)
        for i, op in enumerate(original):
            if not isinstance(op, ir.PushFunctionReference):
                self.assertIs(result[i], op)

    def test_recursive_calls_reserve_local_slots(self):
        functions = lower("""
            function fib(n int) int {
                if n <= 2 { return 2 }
                res := fib(n-1) + fib(n-2)
                return res
            }
            function main() int { return fib(6) }
        """)
        linked = link(functions)
        fib_start = linked.function_starts[functions[1].function_id]
        self.assertEqual(linked.frame_sizes_by_start, {0: 0, fib_start: 2})
        vm = Vm(linked.instructions, 0, frame_sizes_by_start=linked.frame_sizes_by_start)
        vm.run()
        self.assertEqual(vm.stack, [16])

    def test_builtin_result_can_feed_another_builtin(self):
        functions = lower("""
            function twice(n int) int { !!Builtin }
            function consume(n int) { !!Builtin }
            function main() { consume(twice(21)) }
        """)
        seen = []

        def twice(types, stack):
            stack.append(stack.pop() * 2)

        def consume(types, stack):
            seen.append(stack.pop())

        with patch.dict(BUILTINS, {"twice": twice, "consume": consume}):
            linked = link(functions)
        Vm(linked.instructions, 0, builtins=linked.builtins).run()
        self.assertEqual(seen, [42])

    def test_unregistered_builtin_fails_at_link_time(self):
        functions = lower("""
            function unknown(n int) { !!Builtin }
            function main() { unknown(1) }
        """)
        with self.assertRaisesRegex(SourceError, "Unknown builtin 'unknown'"):
            link(functions)

    def test_jump_targets_and_offsets(self):
        functions = lower("""
        function next() {}
        function main() { next() }
        """)
        main, next_function = functions
        ref = next(op for op in main.sized_instructions if isinstance(op, ir.PushFunctionReference))
        start, end, adjacent = ir.Label(), ir.Label(), ir.Label()
        forward = ir.JumpIfZero(end, span=ref.span)
        backward = ir.Jump(start, span=ref.span)
        main.sized_instructions[:] = [start, forward, ref, backward, end]
        next_function.sized_instructions[:] = [adjacent, ir.Jump(adjacent), ir.LoadConstant(7)]
        linked = link(functions)
        result, function_starts = linked.instructions, linked.function_starts
        self.assertEqual(len(result), 5)
        self.assertIsInstance(result[0], ir.JumpIfZero)
        self.assertEqual(result[0].target, 3)
        self.assertEqual(result[0].span, forward.span)
        self.assertIsInstance(result[1], ir.LoadConstant)
        self.assertEqual(result[1].value, 3)
        self.assertIsInstance(result[2], ir.Jump)
        self.assertEqual(result[2].target, 0)
        self.assertIsInstance(result[3], ir.Jump)
        self.assertEqual(result[3].target, 3)
        self.assertIs(forward.target, end)
        self.assertIs(backward.target, start)
        self.assertEqual(link(functions), linked)

    def test_overloaded_operator_expands_before_relocation(self):
        from pathlib import Path
        from lower_ir import get_size
        instances = lower((Path(__file__).resolve().parents[1] / "examples" / "interfaces" / "addable.anvil").read_text())
        main = instances[0]
        overload = next(i for i in instances if i.declaration.name == "__add__")
        operations = [op for i in instances for op in i.sized_instructions if isinstance(op, ir.BinaryOperation)]
        overloaded = next(op for op in operations if op.function_id == overload.function_id)
        builtin = next(op for op in operations if op.function_id is None)
        end = ir.Label()
        jump = ir.Jump(end, span=overloaded.span)
        main.sized_instructions[:] = [jump, overloaded, builtin, end]
        overload.sized_instructions[:] = [ir.LoadConstant(99)]
        linked = link([main, overload])
        result, function_starts = linked.instructions, linked.function_starts
        self.assertEqual(len(result), 5)
        self.assertEqual(result[0].target, 4)
        self.assertEqual(result[1], ir.LoadConstant(4, span=overloaded.span))
        self.assertEqual(result[1].span, overloaded.span)
        self.assertEqual(result[2], ir.CallFunctionWithParamStacSize(get_size(overloaded.left_type) + get_size(overloaded.right_type), span=overloaded.span))
        self.assertEqual(result[2].span, overloaded.span)
        self.assertIs(result[3], builtin)
        self.assertEqual(result[4].value, 99)
        self.assertIs(jump.target, end)
        self.assertEqual(link([main, overload]), linked)
