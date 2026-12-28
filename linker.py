from dataclasses import dataclass
from collections.abc import Callable, Sequence
from ast_nodes import BuiltinType, ClassType, PointerType, Type, UnionType
import bytecode as ir
from bytecode import HeapPointer, Label, LoadConstant, PushFunctionReference, Jump, JumpIfZero, BinaryOperation, CallFunctionWithParamStacSize, SizedInstruction
from bytecode import FunctionId, LinkedInstruction
from heap import Constant, Heap
from lower_ir import LoweredFunction, field_types, get_size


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



type BuiltinHandler = Callable[[Sequence[Type], list[int | Type | HeapPointer], Heap], None]
BUILTINS: dict[str, BuiltinHandler] = {
    "print": builtin_print,
    "malloc": builtin_malloc,
    "free": builtin_free,
    "realloc": builtin_realloc,
    "new": builtin_new,
    "list_append": builtin_list_append,
}


@dataclass(frozen=True)
class LinkedBuiltin:
    handler: BuiltinHandler
    type_arguments: tuple[Type, ...]


@dataclass
class LinkedProgram:
    instructions: list[LinkedInstruction]
    function_starts: dict[FunctionId | None, int]
    builtins: dict[FunctionId, LinkedBuiltin]
    frame_sizes_by_start: dict[int, int]


def link(lowered_program: list[LoweredFunction]) -> LinkedProgram:
    instructions: list[SizedInstruction] = []
    function_starts: dict[FunctionId | None, int] = {}
    frame_sizes_by_start: dict[int, int] = {}
    label_indexes: dict[Label, int] = {}
    builtins: dict[FunctionId, LinkedBuiltin] = {}
    for function in lowered_program:
        if function.declaration.is_builtin:
            name = function.declaration.name
            if name not in BUILTINS:
                raise function.declaration.error(f"Unknown builtin '{name}'")
            if function.function_id is None:
                raise ValueError(f"Missing function ID for builtin '{name}'")
            builtins[function.function_id] = LinkedBuiltin(BUILTINS[name], function.type_arguments)
            continue
        if function.sized_instructions:
            start = len(instructions)
            function_starts[function.function_id] = start
            frame_sizes_by_start[start] = function.frame_size
        for sized_instruction in function.sized_instructions:
            if isinstance(sized_instruction, Label):
                label_indexes[sized_instruction] = len(instructions)
            elif isinstance(sized_instruction, BinaryOperation) and sized_instruction.function_id is not None:
                instructions.append(sized_instruction)
                instructions.append(CallFunctionWithParamStacSize(get_size(sized_instruction.left_type) + get_size(sized_instruction.right_type), span=sized_instruction.span))
            else:

                instructions.append(sized_instruction)
    linked_instructions: list[LinkedInstruction] = []
    for instruction in instructions:
        match instruction:
            case PushFunctionReference(function_id=fid) | BinaryOperation(function_id=fid) if fid is not None:
                # Nonnegative call targets are code addresses. Negative targets encode builtin IDs.
                target = -(fid + 1) if fid in builtins else function_starts[fid]
                linked_instructions.append(LoadConstant(target, span=instruction.span))
            case Jump() | JumpIfZero():
                instruction_type: type[Jump|JumpIfZero] = type(instruction)
                assert isinstance(instruction.target, Label)
                linked_instructions.append(instruction_type(label_indexes[instruction.target], span=instruction.span))
            case (
                LoadConstant() | ir.DereferenceInstruction() | ir.ReturnInstruction()
                | ir.DiscardValue() | ir.Store() | ir.AddUnionPadding() | ir.AddOffset()
                | CallFunctionWithParamStacSize() | ir.PushLocalPointer() | ir.DangerouslyPullValueOfTypeFromUnion()
            ):
                linked_instructions.append(instruction)
            case BinaryOperation(function_id=None):
                linked_instructions.append(instruction)
            case _:
                raise ValueError(f"Unhandled instruction: {instruction!r}")



    return LinkedProgram(linked_instructions, function_starts, builtins, frame_sizes_by_start)
