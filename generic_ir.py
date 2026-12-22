from dataclasses import dataclass
from typing import TypeAlias

from ast_nodes import FunctionDecl, MethodSignature, TypeRef


@dataclass
class LoadConstant:
    value: str|int


@dataclass
class BinaryOperation:
    operator: str
    left_type: TypeRef
    right_type: TypeRef


@dataclass
class DereferenceInstruction:
    type: TypeRef
    


@dataclass
class FieldOffset():
    obejct_type: TypeRef
    field_name: str


@dataclass
class AddOffset:
    amount: FieldOffset
    new_size: TypeRef

    




@dataclass
class PushFunctionReference:
    callee: FunctionDecl | MethodSignature
    arguments: list[TypeRef]
    type_arguments: tuple[TypeRef, ...]

    
@dataclass
class CallFunctionWithParamStacSize:
    size: list[TypeRef]
    


@dataclass
class placeLocalVariableAbsolutePointerOnStack:
    local_variable_id: int

    

@dataclass
class ReturnInstruction:
    value_type: TypeRef | None


@dataclass
class DiscardValue:
    type: TypeRef


class Label:
    """A zero-width jump target identified by object identity."""


@dataclass
class Jump:
    target: Label


@dataclass
class JumpIfZero:
    """Pop the condition on either path."""
    target: Label


@dataclass
class DeclareLocal:
    """Frame metadata only. Executing a loop does not allocate another slot."""
    local_id: int
    type: TypeRef


@dataclass
class Store:
    """Consume a destination pointer followed by a value."""
    target_type: TypeRef
    value_type: TypeRef



GenericInstruction: TypeAlias = (
    LoadConstant
    | BinaryOperation
    | DereferenceInstruction
    | AddOffset
    | PushFunctionReference
    | CallFunctionWithParamStacSize
    | placeLocalVariableAbsolutePointerOnStack
    | ReturnInstruction
    | DiscardValue
    | Label
    | Jump
    | JumpIfZero
    | DeclareLocal
    | Store
)
