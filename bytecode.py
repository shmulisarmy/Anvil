from copy import deepcopy
from dataclasses import dataclass, field

from ast_nodes import FunctionDecl, MethodSignature, Type, TypeRef
from diagnostics import SourceRange


type FunctionId = int


@dataclass(eq=False)
class LocatedInstruction:
    # Keep label identity and ignore source metadata in instruction comparisons.
    span: SourceRange | None = field(default=None, kw_only=True, repr=False, compare=False)


@dataclass
class LoadConstant(LocatedInstruction):
    value: str | int | TypeRef | Type | None


@dataclass
class AddUnionPadding[T: (TypeRef, Type, int), T2: (TypeRef, Type)](LocatedInstruction):
    full_union_size: T
    type_inside: T2


@dataclass
class BinaryOperation[T: (TypeRef, Type)](LocatedInstruction):
    operator: str
    left_type: T
    right_type: T
    function_id: FunctionId | None = field(default=None, kw_only=True)


@dataclass
class DereferenceInstruction[T: (TypeRef, Type, int)](LocatedInstruction):
    type: T


@dataclass
class FieldOffset[T: (TypeRef, Type)]:
    obejct_type: T
    field_name: str


@dataclass
class AddOffset[T: (TypeRef, Type, int), Amount: FieldOffset | int](LocatedInstruction):
    amount: Amount
    new_size: T


@dataclass
class PushFunctionReference[T: (TypeRef, Type)](LocatedInstruction):
    callee: FunctionDecl | MethodSignature
    type_arguments: tuple[T, ...]
    function_id: FunctionId | None = field(default=None, kw_only=True)


@dataclass
class PushMethodReference[T: (TypeRef, Type)](PushFunctionReference[T]):
    """A signature needs its receiver type to identify the implementation."""
    receiver_type: T


@dataclass
class CallFunctionWithParamStacSize[T: list | int](LocatedInstruction):
    size: T


@dataclass
class placeLocalVariableAbsolutePointerOnStack(LocatedInstruction):
    local_variable_id: int


@dataclass
class PushLocalPointer(LocatedInstruction):
    offset: int


@dataclass
class ReturnInstruction[T: (TypeRef, Type, int)](LocatedInstruction):
    value_type: T | None


@dataclass
class DiscardValue[T: (TypeRef, Type, int)](LocatedInstruction):
    type: T


class Label(LocatedInstruction):
    """A zero-width jump target identified by object identity."""


@dataclass
class Jump(LocatedInstruction):
    target: Label | int


@dataclass
class JumpIfZero(LocatedInstruction):
    """Pop the condition on either path."""
    target: Label | int


@dataclass
class DeclareLocal[T: (TypeRef, Type)](LocatedInstruction):
    """Frame metadata only. Executing a loop does not allocate another slot."""
    local_id: int
    type: T


@dataclass
class Store[T: (TypeRef, Type, int)](LocatedInstruction):
    """Consume a destination pointer followed by a value."""
    target_type: T
    value_type: T



@dataclass
class DangerouslyPullValueOfTypeFromUnion[T: (TypeRef, Type, int), T2: (TypeRef, Type)](LocatedInstruction):
    UnionSize: T
    TypeToPullOut: T2





#vm stack value type
@dataclass
class HeapPointer(LocatedInstruction):
    mem: int

    def __iadd__(self, amount: int):
        copy = deepcopy(self)
        copy.mem+=amount
        return copy






type MemoryInstruction[T: (TypeRef, Type, int)] = (
    DereferenceInstruction[T] | ReturnInstruction[T] | DiscardValue[T] | Store[T] | AddUnionPadding[T] 
)

type Instruction[T: (TypeRef, Type)] = (
    LoadConstant
    | BinaryOperation[T]
    | MemoryInstruction[T]
    | DangerouslyPullValueOfTypeFromUnion[T, T]
    | AddOffset[T, FieldOffset[T]]
    | PushFunctionReference[T]
    | CallFunctionWithParamStacSize[list[T]]
    | placeLocalVariableAbsolutePointerOnStack
    | Label
    | Jump
    | JumpIfZero
    | DeclareLocal[T]
)

GenericInstruction = Instruction[TypeRef]
ConcreteInstruction = Instruction[Type]

# Operators and function references still need concrete types for dispatch.
type SizedInstruction = (
    LoadConstant
    | BinaryOperation[Type]
    | MemoryInstruction[int]
    | DangerouslyPullValueOfTypeFromUnion[int, Type]
    | AddOffset[int, int]
    | PushFunctionReference[Type]
    | CallFunctionWithParamStacSize[int]
    | PushLocalPointer
    | Label
    | Jump
    | JumpIfZero
)


type LinkedInstruction = (
    LoadConstant
    | BinaryOperation[Type]
    | MemoryInstruction[int]
    | DangerouslyPullValueOfTypeFromUnion[int, Type]
    | AddOffset[int, int]
    | CallFunctionWithParamStacSize[int]
    | PushLocalPointer
    | Jump
    | JumpIfZero
)

