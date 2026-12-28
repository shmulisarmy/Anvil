from dataclasses import dataclass
from collections.abc import Callable, Sequence
from ast_nodes import BuiltinType, ClassType, PointerType, Type, UnionType
from builtin_functions import BUILTINS, BuiltinHandler
import bytecode as ir
from bytecode import HeapPointer, Label, LoadConstant, PushFunctionReference, Jump, JumpIfZero, BinaryOperation, CallFunctionWithParamStacSize, SizedInstruction
from bytecode import FunctionId, LinkedInstruction
from heap import Constant, Heap
from lower_ir import LoweredFunction, field_types, get_size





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
