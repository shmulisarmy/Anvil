from contextlib import redirect_stdout
from io import StringIO
import unittest

from ast_nodes import INT
from heap import Heap
from builtin_functions import builtin_print
from linker import link
from tests.test_lower_ir import lower
from vm import Vm


class BuiltinPrintTests(unittest.TestCase):
    def test_consumes_only_argument(self):
        stack = [99, 42]
        with redirect_stdout(StringIO()) as output:
            builtin_print([INT], stack, Heap())
        self.assertEqual(output.getvalue(), "42\n")
        self.assertEqual(stack, [99])

    def test_nested_generic_and_padded_union(self):
        functions = lower("""
            class Pair[T:any] {
                first T
                second T
            }
            class Person {
                id union[int, Pair[int]]
                age int
            }
            function print[T:any](item T) {
                !!Builtin
            }
            function main() {
                pair := Pair[int]{3, 4}
                a := Person{id: pair, age: 23}
                b := Person{id: 2, age: 28}
                if 1 == 0 {
                    print(99)
                }
                print(a)
                print(b)
                print(a.age)
            }
        """)
        linked = link(functions)
        vm = Vm(linked.instructions, 0, stack=[0] * functions[0].frame_size, builtins=linked.builtins)
        with redirect_stdout(StringIO()) as output:
            vm.run()
        self.assertEqual(output.getvalue(),
                         "{id: {first: 3, second: 4}, age: 23}\n{id: 2, age: 28}\n23\n")
        self.assertEqual(vm.stack, [])
