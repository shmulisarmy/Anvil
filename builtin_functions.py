from collections.abc import Callable, Sequence
from ast_nodes import BuiltinType, ClassType, PointerType, Type, UnionType
from bytecode import HeapPointer
from heap import Constant, Heap
from lower_ir import field_types, get_size



def _format_value(t: Type, memory: list[Constant] | Heap, offset: int, heap: Heap) -> str:
    match t:
        case BuiltinType("int" | "bool"):
            return str(memory[offset])
        case ClassType() if t.declaration.name == "List":
            values = []
            length = memory[offset]
            inner_type = t.arguments[0]
            size = get_size(inner_type)
            heap_pointer = memory[offset+2]
            assert isinstance(heap_pointer, HeapPointer)
            print(f"{size=}")
            assert isinstance(length, int)
            for i in range(length):
                values.append(_format_value(inner_type, heap, heap_pointer.mem + i * size, heap))
            return "[" + ", ".join(values) + "]"
        case ClassType():
            fields = []
            for name, field_type in field_types(t):
                fields.append(f"{name}: {_format_value(field_type, memory, offset, heap)}")
                offset += get_size(field_type)
            return "{" + ", ".join(fields) + "}"
        case UnionType(members):
            active = memory[offset]
            if not isinstance(active, Type) or active not in members:
                raise ValueError("Invalid union tag in print argument")
            return _format_value(active, memory, offset + 1, heap)
        case PointerType():
            return f"pointer({memory[offset]})"
        case _:
            raise NotImplementedError(f"Cannot print {t}")


def builtin_print(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    value_type, = type_args
    start = len(stack) - get_size(value_type)
    if start < 0:
        raise ValueError("Missing stack slots for print argument")
    print(_format_value(value_type, stack, start, heap))
    del stack[start:]



def builtin_malloc(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    amount = stack.pop()
    assert isinstance(amount, int)
    stack.append(HeapPointer(heap.malloc(amount)))

def builtin_new(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    amount = get_size(type_args[0])
    assert isinstance(amount, int)
    v = stack[-amount:len(stack)]
    del stack[-amount:len(stack)]
    stack.append(heap.malloc_from(v))


def builtin_realloc(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    new_size = stack.pop()
    address = stack[-1]
    assert isinstance(address, HeapPointer)
    assert isinstance(new_size, int)
    address.mem = heap.realloc(address.mem, new_size)

def builtin_free(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    pointer = stack.pop()
    assert isinstance(pointer, HeapPointer)
    heap.free(pointer.mem)


def builtin_list_append(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    size = get_size(type_args[0])
    value_to_append = stack[-size:len(stack)]
    del stack[-size:len(stack)]
    pointer_to_list = stack.pop()
    assert isinstance(pointer_to_list, int)
    length = stack[pointer_to_list]
    cap = stack[pointer_to_list+1]
    assert isinstance(length, int)
    assert isinstance(cap, int)
    if length == cap:
        stack[pointer_to_list+2].mem = heap.realloc(stack[pointer_to_list+2].mem, (cap*size)*2)
        cap*=2
        stack[pointer_to_list+1] = cap
    slot = stack[pointer_to_list+2].mem+(size*length)
    heap[slot:slot+size] = value_to_append
    length+=1
    stack[pointer_to_list] = length

def builtin_get_item(type_args: Sequence[Type], stack: list[int | Type | HeapPointer], heap: Heap) -> None:
    size = get_size(type_args[0])
    index = stack.pop()
    assert isinstance(index, int)
    pointer_to_list = stack.pop()
    assert isinstance(pointer_to_list, int)
    length = stack[pointer_to_list]
    assert isinstance(length, int)
    assert index < length
    slot = stack[pointer_to_list+2].mem+(size*index)
    stack.extend(heap[slot:slot+size])
    


type BuiltinHandler = Callable[[Sequence[Type], list[int | Type | HeapPointer], Heap], None]
BUILTINS: dict[str, BuiltinHandler] = {
    "print": builtin_print,
    "malloc": builtin_malloc,
    "free": builtin_free,
    "realloc": builtin_realloc,
    "new": builtin_new,
    "list_append": builtin_list_append,
    "get_item": builtin_get_item
,
}