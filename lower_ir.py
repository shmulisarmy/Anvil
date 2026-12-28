"""Specialize reachable functions, discover callees, then lay out stack slots."""

from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, fields
from typing import TypeAlias, cast

import bytecode as ir
from ast_nodes import (
    BuiltinType, ClassDecl, ClassType, FunctionDecl, GenericParameter, MethodSignature,
    PointerType, Type, TypeRef, UnionType, VOID,
)
from compile import OPERATORS, function_result
from compiler_tools import resolve_type_reference
from generate_ir import generate_block_ir


type TypeKey = (
    tuple[type[BuiltinType], str]
    | tuple[type[ClassType], int, tuple[TypeKey, ...]]
    | tuple[type[PointerType], TypeKey]
    | tuple[type[UnionType], tuple[TypeKey, ...]]
)
type CallSite = ir.PushFunctionReference[Type] | ir.BinaryOperation[Type]
type Operand[T: (TypeRef, Type)] = (
    T | ir.FieldOffset[T] | list[Operand[T]] | tuple[Operand[T], ...]
    | ir.Label | FunctionDecl | MethodSignature | str | int | None
)


@dataclass(frozen=True)
class LocalVariable:
    offset: int
    size: int


@dataclass
class SpecializedFunction:
    declaration: FunctionDecl
    type_arguments: tuple[Type, ...]
    parameter_types: tuple[Type, ...]
    return_type: Type
    instructions: list[ir.ConcreteInstruction]


@dataclass
class LoweredFunction(SpecializedFunction):
    sized_instructions: list[ir.SizedInstruction]
    local_variables: dict[int, LocalVariable]
    frame_size: int
    function_id: ir.FunctionId | None = None


def _type_key(t: Type) -> TypeKey:
    """Types contain mutable lists. Compare class declarations by identity."""
    match t:
        case BuiltinType(name):
            return (BuiltinType, name)
        case ClassType(cls, args):
            return (ClassType, id(cls), tuple(map(_type_key, args)))
        case PointerType(target):
            return (PointerType, _type_key(target))
        case UnionType(members):
            return (UnionType, tuple(map(_type_key, members)))
        case GenericParameter(name):
            raise ValueError(f"Unresolved type parameter {name}")


def _bindings(declaration: FunctionDecl | ClassDecl,
              args: tuple[Type, ...]) -> dict[GenericParameter, Type]:
    bindings: dict[GenericParameter, Type] = {}
    for name, actual in zip(declaration.type_parameters, args, strict=True):
        parameter = resolve_type_reference(declaration, TypeRef(name))
        if not isinstance(parameter, GenericParameter):
            raise declaration.error(f"Expected a generic parameter for '{name}'")
        bindings[parameter] = actual
    return bindings


def field_types(owner: ClassType) -> Iterator[tuple[str, Type]]:
    cls = owner.declaration
    bindings = _bindings(cls, tuple(owner.arguments))
    for field in cls.fields:
        yield field.name, resolve_type_reference(cls, field.type, bindings)


def get_field_offset(field: ir.FieldOffset[Type]) -> int:
    owner = field.obejct_type
    if not isinstance(owner, ClassType):
        raise ValueError("Field offsets require a concrete class")
    offset = 0
    for name, t in field_types(owner):
        if name == field.field_name:
            return offset
        offset += get_size(t)
    raise owner.declaration.error(f"Unknown field '{field.field_name}'")


def get_size(t: Type) -> int:
    """Number of inline slots. A pointer never includes the pointed-to storage."""
    match t:
        case BuiltinType("void"):
            return 0
        case BuiltinType("int" | "bool"):
            return 1
        case PointerType():
            return 1
        case BuiltinType("string"):
            return 4  # length, capacity, address, heap flag
        case UnionType(members):
            # Reserve one slot for the active member's concrete Type. IR doesn't write it yet.
            return 1 + max(map(get_size, members), default=0)
        case ClassType():
            return sum(get_size(field_type) for _, field_type in field_types(t))
        case _:
            raise ValueError(f"Cannot size unresolved or unsupported type {t}")


def specialize_function(fn: FunctionDecl, args: tuple[Type, ...],
                        code: list[ir.GenericInstruction]) -> SpecializedFunction:
    bindings = _bindings(fn, args)

    def resolve(ref: TypeRef) -> Type:
        return resolve_type_reference(fn, ref, bindings)

    # Labels belong to one instance. A jump and its destination share the same copy.
    labels = {op: ir.Label(span=op.span) for op in code if isinstance(op, ir.Label)}

    def operand(value: Operand[TypeRef]) -> Operand[Type]:
        match value:
            case TypeRef():
                return resolve(value)
            case ir.FieldOffset(owner, name):
                return ir.FieldOffset(resolve(owner), name)
            case ir.Label():
                return labels[value]
            case list():
                return list(map(operand, value))
            case tuple():
                return tuple(map(operand, value))
            case _:
                # Callee declarations are symbols, not part of the caller's type scope.
                return value

    instructions: list[ir.ConcreteInstruction] = []
    for op in code:
        if isinstance(op, ir.Label):
            instructions.append(labels[op])
        else:
            # The same dataclass constructor now receives Type fields instead of TypeRef.
            constructor = cast(Callable[..., ir.ConcreteInstruction], type(op))
            concrete = constructor(span=op.span, **{
                field.name: operand(getattr(op, field.name)) for field in fields(op) if field.name != "span"
            })
            instructions.append(concrete)
    parameter_types = tuple(resolve(p.type) for p in fn.parameters)
    return SpecializedFunction(fn, args, parameter_types, resolve(function_result(fn)), instructions)


def lower_to_sizes(instance: SpecializedFunction) -> LoweredFunction:
    """Allocate the frame and translate memory operands into slot counts and offsets."""
    local_variables: dict[int, LocalVariable] = {}
    frame_size = 0

    def reserve(local_id: int, t: Type) -> None:
        nonlocal frame_size
        size = get_size(t)
        local_variables[local_id] = LocalVariable(frame_size, size)
        frame_size += size

    fn = instance.declaration
    for parameter, t in zip(fn.parameters, instance.parameter_types, strict=True):
        assert parameter.local_id is not None
        reserve(parameter.local_id, t)

    sized: list[ir.SizedInstruction] = []
    for instruction in instance.instructions:
        match instruction:
            case ir.DeclareLocal(local_id, t):
                reserve(local_id, t)
            case ir.placeLocalVariableAbsolutePointerOnStack(local_id):
                sized.append(ir.PushLocalPointer(local_variables[local_id].offset, span=instruction.span))
            case ir.DereferenceInstruction(t):
                sized.append(ir.DereferenceInstruction(get_size(t), span=instruction.span))
            case ir.AddOffset(field, t):
                sized.append(ir.AddOffset(get_field_offset(field), get_size(t), span=instruction.span))
            case ir.AddUnionPadding(union, member):
                sized.append(ir.AddUnionPadding(get_size(union), get_size(member), span=instruction.span))
            case ir.DangerouslyPullValueOfTypeFromUnion(union, member):
                sized.append(ir.DangerouslyPullValueOfTypeFromUnion(get_size(union), member, span=instruction.span))
            case ir.Store(target, value):
                sized.append(ir.Store(get_size(target), get_size(value), span=instruction.span))
            case ir.ReturnInstruction(value):
                size = 0 if value is None else get_size(value)
                sized.append(ir.ReturnInstruction(size, span=instruction.span))
            case ir.DiscardValue(t):
                sized.append(ir.DiscardValue(get_size(t), span=instruction.span))
            case ir.CallFunctionWithParamStacSize(arguments):
                sized.append(ir.CallFunctionWithParamStacSize(sum(map(get_size, arguments)), span=instruction.span))
            case _:
                sized.append(instruction)

    return LoweredFunction(fn, instance.type_arguments, instance.parameter_types,
                           instance.return_type, instance.instructions, sized, local_variables, frame_size)


def _callees(code: list[ir.ConcreteInstruction]) -> Iterator[tuple[CallSite, FunctionDecl, tuple[Type, ...]]]:
    for op in code:
        match op:
            case ir.PushFunctionReference(FunctionDecl() as fn, args):
                yield op, fn, args
                continue
            case ir.PushMethodReference(MethodSignature(name), _, owner):
                pass
            case ir.BinaryOperation(operator, owner, _):
                name = OPERATORS[operator]
            case _:
                continue
        # An interface call or overloaded operator acquires its implementation
        # only once we know the concrete receiver. Primitives have no body.
        if isinstance(owner, ClassType):
            method = owner.declaration.get_method(name)
            if method is None:
                raise owner.declaration.error(f"Missing method '{name}' on {owner.declaration.name}")
            yield op, method, tuple(owner.arguments)


# Python's id() for a FunctionDecl.
FunctionDeclId: TypeAlias = int


def lower_program(main: FunctionDecl) -> list[LoweredFunction]:
    """Return reachable instances in FIFO order, including bodyless builtins."""
    if main.type_parameters:
        raise main.error("main cannot be generic")

    queue: deque[tuple[ir.FunctionId, FunctionDecl, tuple[Type, ...]]] = deque()
    function_ids: dict[tuple[FunctionDeclId, tuple[TypeKey, ...]], ir.FunctionId] = {}
    templates: dict[FunctionDeclId, list[ir.GenericInstruction]] = {}
    result: list[LoweredFunction] = []

    def enqueue(fn: FunctionDecl, args: tuple[Type, ...]) -> ir.FunctionId:
        try:
            key = (id(fn), tuple(map(_type_key, args)))
        except RecursionError:
            raise fn.error(
                f"Type arguments for '{fn.name}' are nested too deeply. "
                "Check for recursive calls that keep growing the type."
            ) from None
        if key not in function_ids:
            # FIFO order makes each ID the index of its body in the result.
            function_id = len(function_ids)
            function_ids[key] = function_id
            queue.append((function_id, fn, args))
        return function_ids[key]

    enqueue(main, ())
    while queue:
        function_id, fn, args = queue.popleft()
        declaration_id: FunctionDeclId = id(fn)
        if declaration_id not in templates:
            templates[declaration_id] = generate_block_ir(fn.body)
        instance = specialize_function(fn, args, templates[declaration_id])
        if not fn.is_builtin and instance.return_type == VOID and (not instance.instructions or not isinstance(instance.instructions[-1], ir.ReturnInstruction)):
            instance.instructions.append(ir.ReturnInstruction(None, span=fn.span))
        for site, callee, type_arguments in _callees(instance.instructions):
            site.function_id = enqueue(callee, type_arguments)
        lowered = lower_to_sizes(instance)
        lowered.function_id = function_id
        result.append(lowered)

    return result
