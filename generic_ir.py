from dataclasses import dataclass, field

from ast_nodes import FunctionDecl, MethodSignature, Type, TypeRef
from diagnostics import SourceRange


@dataclass(eq=False)
class LocatedInstruction:
    # Keep label identity and ignore source metadata in instruction comparisons.
    span: SourceRange | None = field(default=None, kw_only=True, repr=False, compare=False)


@dataclass
class LoadConstant(LocatedInstruction):
    value: str | int


@dataclass
class BinaryOperation[T: (TypeRef, Type)](LocatedInstruction):
    operator: str
    left_type: T
    right_type: T


@dataclass
class DereferenceInstruction[T: (TypeRef, Type)](LocatedInstruction):
    type: T


@dataclass
class FieldOffset[T: (TypeRef, Type)]:
    obejct_type: T
    field_name: str


@dataclass
class AddOffset[T: (TypeRef, Type)](LocatedInstruction):
    amount: FieldOffset[T]
    new_size: T


@dataclass
class PushFunctionReference[T: (TypeRef, Type)](LocatedInstruction):
    callee: FunctionDecl | MethodSignature
    arguments: list[T]
    type_arguments: tuple[T, ...]


@dataclass
class CallFunctionWithParamStacSize[T: (TypeRef, Type)](LocatedInstruction):
    size: list[T]


@dataclass
class placeLocalVariableAbsolutePointerOnStack(LocatedInstruction):
    local_variable_id: int


@dataclass
class ReturnInstruction[T: (TypeRef, Type)](LocatedInstruction):
    value_type: T | None


@dataclass
class DiscardValue[T: (TypeRef, Type)](LocatedInstruction):
    type: T


class Label(LocatedInstruction):
    """A zero-width jump target identified by object identity."""


@dataclass
class Jump(LocatedInstruction):
    target: Label


@dataclass
class JumpIfZero(LocatedInstruction):
    """Pop the condition on either path."""
    target: Label


@dataclass
class DeclareLocal[T: (TypeRef, Type)](LocatedInstruction):
    """Frame metadata only. Executing a loop does not allocate another slot."""
    local_id: int
    type: T


@dataclass
class Store[T: (TypeRef, Type)](LocatedInstruction):
    """Consume a destination pointer followed by a value."""
    target_type: T
    value_type: T


type Instruction[T: (TypeRef, Type)] = (
    LoadConstant
    | BinaryOperation[T]
    | DereferenceInstruction[T]
    | AddOffset[T]
    | PushFunctionReference[T]
    | CallFunctionWithParamStacSize[T]
    | placeLocalVariableAbsolutePointerOnStack
    | ReturnInstruction[T]
    | DiscardValue[T]
    | Label
    | Jump
    | JumpIfZero
    | DeclareLocal[T]
    | Store[T]
)

GenericInstruction = Instruction[TypeRef]
ConcreteInstruction = Instruction[Type]
