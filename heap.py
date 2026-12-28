from bisect import bisect_left
from collections.abc import Iterable
from typing import cast, overload

from ast_nodes import Type
from bytecode import HeapPointer


Constant = int | Type | HeapPointer


class Heap:
    """Slot-addressed VM memory. Address zero is null. Fresh slots read as zero."""

    def __init__(self):
        self._slots: list[Constant | None] = [None]
        self._sizes: dict[int, int] = {}
        self._holes: list[tuple[int, int]] = []  # sorted, disjoint [start, end) ranges

    def __repr__(self) -> str:
        blocks = {
            start: self._slots[start:start + size]
            for start, size in sorted(self._sizes.items())
        }
        return f"Heap({blocks!r})"

    def _checked_slice(self, address: slice) -> slice:
        """Check a contiguous range without clipping addresses or wrapping negatives."""
        if address.step not in (None, 1):
            raise ValueError("Heap slices must be contiguous")
        start = 1 if address.start is None else address.start
        stop = len(self._slots) if address.stop is None else address.stop
        if not 0 <= start <= stop <= len(self._slots):
            raise IndexError(f"Invalid heap range {start}:{stop}")
        for i in range(start, stop):
            if self._slots[i] is None:
                raise IndexError(f"Invalid heap address {i}")
        return slice(start, stop)

    @overload
    def __getitem__(self, address: int) -> Constant: ...
    @overload
    def __getitem__(self, address: slice) -> list[Constant]: ...

    def __getitem__(self, address: int | slice) -> Constant | list[Constant]:
        if isinstance(address, slice):
            return cast(list[Constant], self._slots[self._checked_slice(address)])
        if 0 < address < len(self._slots):
            value = self._slots[address]
            if value is not None:
                return value
        raise IndexError(f"Invalid heap address {address}")

    @overload
    def __setitem__(self, address: int, value: Constant) -> None: ...
    @overload
    def __setitem__(self, address: slice, value: Iterable[Constant]) -> None: ...

    def __setitem__(self, address: int | slice, value: Constant | Iterable[Constant]) -> None:
        if isinstance(address, slice):
            if isinstance(value, Constant):
                raise TypeError("Heap slice assignment requires an iterable of values")
            values = list(value)
            target = self._checked_slice(address)
            if len(values) != target.stop - target.start:
                raise ValueError("Heap slice assignment cannot resize memory")
            if not all(isinstance(item, Constant) for item in values):
                raise TypeError("Expected heap constants")
            self._slots[target] = values
            return
        if not isinstance(value, Constant):
            raise TypeError("Expected a heap constant")
        self[address]  # Check that the slot is live.
        self._slots[address] = value

    def get(self, address: int) -> Constant:
        return self[address]

    def set(self, address: int, value: Constant) -> None:
        self[address] = value

    def malloc(self, size: int) -> int:
        """Allocate size slots and return the base address, or zero for size zero."""
        if size < 0:
            raise ValueError("Negative allocation size")
        if size == 0:
            return 0
        for i, (start, end) in enumerate(self._holes):
            if end - start >= size:
                self._take(i, size)
                self._sizes[start] = size
                return start

        start = len(self._slots)
        self._slots.extend([0] * size)
        self._sizes[start] = size
        return start

    def malloc_from(self, values: Iterable[Constant]) -> HeapPointer:
        """Copy values into a new allocation and return its VM pointer."""
        items = list(values)
        address = self.malloc(len(items))
        try:
            self[address:address + len(items)] = items
        except Exception:
            self.free(address)
            raise
        return HeapPointer(address)

    def realloc(self, address: int, size: int) -> int:
        """Preserve the common prefix. Use the returned address after resizing."""
        if address == 0:
            return self.malloc(size)
        if size < 0:
            raise ValueError("Negative allocation size")
        if size == 0:
            self.free(address)
            return 0

        old_size = self._size(address)
        end = address + old_size
        extra = size - old_size
        if extra < 0:
            self._release(address + size, end)
        elif extra > 0:
            if end == len(self._slots):
                self._slots.extend([0] * extra)
            else:
                i = bisect_left(self._holes, (end,))
                if (i < len(self._holes)
                        and self._holes[i][0] == end
                        and self._holes[i][1] >= end + extra):
                    self._take(i, extra)
                else:
                    new = self.malloc(size)
                    self._slots[new:new + old_size] = self._slots[address:end]
                    self.free(address)
                    return new
        self._sizes[address] = size
        return address

    def free(self, address: int) -> None:
        """Release a live allocation by base address. Freeing null does nothing."""
        if address:
            self._release(address, address + self._size(address))
            del self._sizes[address]

    def _size(self, address: int) -> int:
        if address not in self._sizes:
            raise ValueError(f"No live allocation starts at {address}")
        return self._sizes[address]

    def _take(self, i: int, size: int) -> None:
        start, end = self._holes[i]
        self._slots[start:start + size] = [0] * size
        if start + size == end:
            self._holes.pop(i)
        else:
            self._holes[i] = (start + size, end)

    def _release(self, start: int, end: int) -> None:
        released = slice(start, end)
        i = bisect_left(self._holes, (start,))
        if i < len(self._holes) and self._holes[i][0] == end:
            _, end = self._holes.pop(i)
        if i and self._holes[i - 1][1] == start:
            i -= 1
            start, _ = self._holes.pop(i)
        if end == len(self._slots):
            del self._slots[start:]
        else:
            self._slots[released] = [None] * (released.stop - released.start)
            self._holes.insert(i, (start, end))
