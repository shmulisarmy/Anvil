import unittest

from ast_nodes import INT
from bytecode import HeapPointer, Store
from heap import Heap
from vm import Vm


class HeapTests(unittest.TestCase):
    def setUp(self):
        self.heap = Heap()

    def test_malloc_from_copies_a_slice_and_returns_a_pointer(self):
        stack = [99, INT, 42, HeapPointer(1)]
        ptr = self.heap.malloc_from(stack[1:])
        self.assertIsInstance(ptr, HeapPointer)
        self.assertEqual(self.heap[ptr.mem:ptr.mem + 3], stack[1:])
        self.assertEqual(self.heap.malloc(1), ptr.mem + 3)

    def test_malloc_from_empty_or_invalid_values_leaves_heap_empty(self):
        self.assertEqual(self.heap.malloc_from([]).mem, 0)
        with self.assertRaises(TypeError):
            self.heap.malloc_from([1, None])
        self.assertEqual(self.heap.malloc(1), 1)

    def test_vm_stores_heap_pointer_and_consumes_only_operands(self):
        dest = HeapPointer(self.heap.malloc(2))
        ptr = HeapPointer(self.heap.malloc(1))
        vm = Vm([Store(2, 2)], 0, stack=[99, dest, ptr, 42], heap=self.heap)
        vm.run()
        self.assertEqual(self.heap[dest.mem:dest.mem + 2], [ptr, 42])
        self.assertEqual(vm.stack, [99])

    def test_failed_heap_store_preserves_stack_and_memory(self):
        dest = HeapPointer(self.heap.malloc(1))
        operands = [99, dest, 42, 43]
        vm = Vm([Store(2, 2)], 0, stack=operands.copy(), heap=self.heap)
        with self.assertRaises(IndexError):
            vm.run()
        self.assertEqual(vm.stack, operands)
        self.assertEqual(self.heap[dest.mem], 0)

    def test_slice_reads_copy_and_writes_preserve_neighbors(self):
        h = self.heap
        p = h.malloc(5)
        h[p + 1:p + 4] = [INT, 10, 20]
        values = h[p + 1:p + 4]
        self.assertEqual(values, [INT, 10, 20])
        values[1] = 99
        self.assertEqual(h[p:p + 5], [0, INT, 10, 20, 0])
        h[p + 2:p + 5] = h[p + 1:p + 4]
        self.assertEqual(h[p:p + 5], [0, INT, INT, 10, 20])

    def test_slice_rejects_resize_and_invalid_ranges_before_writing(self):
        h = self.heap
        p = h.malloc(2)
        h[p:p + 2] = [10, 20]
        for values in ([1], [1, 2, 3]):
            with self.assertRaises(ValueError):
                h[p:p + 2] = values
        with self.assertRaises(ValueError):
            h[p:p + 2:2] = [1]
        for address in (slice(0, 2), slice(-1, 1), slice(p + 1, p + 3)):
            with self.assertRaises(IndexError):
                _ = h[address]
            with self.assertRaises(IndexError):
                h[address] = [1, 2]
        self.assertEqual(h[p:p + 2], [10, 20])

    def test_slice_cannot_cross_a_freed_slot(self):
        h = self.heap
        a, b, c = [h.malloc(1) for _ in range(3)]
        h.free(b)
        with self.assertRaises(IndexError):
            h[a:c + 1] = [1, 2, 3]
        with self.assertRaises(IndexError):
            _ = h[a:c + 1]
        self.assertEqual((h[a], h[c]), (0, 0))

    def test_get_and_set_share_indexed_slots(self):
        h = self.heap
        p = h.malloc(2)
        h[p] = INT
        h.set(p + 1, 42)
        self.assertIs(h.get(p), INT)
        self.assertEqual(h.get(p + 1), 42)
        self.assertEqual(h[p + 1], 42)

    def test_get_and_set_reject_invalid_addresses(self):
        h = self.heap
        p = h.malloc(1)
        h.malloc(1)
        h.free(p)
        for address in (-1, 0, p, p + 2):
            with self.assertRaises(IndexError):
                h.get(address)
            with self.assertRaises(IndexError):
                h.set(address, 42)

    def test_vm_heaps_are_independent(self):
        a, b = Vm([], 0), Vm([], 0)
        address = a.heap.malloc(1)
        self.assertEqual(address, b.heap.malloc(1))
        a.heap[address] = 123
        self.assertEqual(b.heap[address], 0)

    def test_move_preserves_type_and_value(self):
        h = self.heap
        p = h.malloc(2)
        h[p], h[p + 1] = INT, 42
        neighbor = h.malloc(1)
        h[neighbor] = 7
        q = h.realloc(p, 3)
        self.assertIs(h[q], INT)
        self.assertEqual((h[q + 1], h[q + 2], h[neighbor]), (42, 0, 7))
        with self.assertRaises(IndexError):
            h[p] = 1

    def test_shrink_and_regrow_in_place(self):
        h = self.heap
        p = h.malloc(4)
        h[p], h[p + 1] = 5, 6
        h.malloc(1)
        self.assertEqual(h.realloc(p, 1), p)
        with self.assertRaises(IndexError):
            _ = h[p + 1]
        self.assertEqual(h.realloc(p, 3), p)
        self.assertEqual((h[p], h[p + 1]), (5, 0))
        self.assertEqual(h.malloc(1), p + 3)

    def test_merge_neighbors_and_release_tail(self):
        h = self.heap
        a, b, c, d = [h.malloc(2) for _ in range(4)]
        h.free(c)
        h.free(a)
        h.free(b)
        self.assertEqual(h.malloc(6), a)
        h.free(a)
        h.free(d)
        self.assertEqual(h.malloc(10), a)
        self.assertEqual(h.realloc(a, 12), a)

    def test_null_and_zero_size(self):
        h = self.heap
        h.free(0)
        self.assertEqual(h.malloc(0), 0)
        p = h.realloc(0, 1)
        h[p] = 9
        self.assertEqual(h.realloc(p, 0), 0)
        with self.assertRaises(ValueError):
            h.free(p)

    def test_invalid_operations_preserve_allocation(self):
        h = self.heap
        p = h.malloc(2)
        h[p] = 8
        for address in (-1, 0, p + 2):
            with self.assertRaises(IndexError):
                _ = h[address]
        with self.assertRaises(ValueError):
            h.free(p + 1)
        with self.assertRaises(ValueError):
            h.realloc(p + 1, 3)
        with self.assertRaises(ValueError):
            h.realloc(p, -1)
        with self.assertRaises(ValueError):
            h.malloc(-1)
        self.assertEqual(h[p], 8)
