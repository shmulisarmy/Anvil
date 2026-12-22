"""Specialize reachable functions without changing the stack instruction set."""

from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, fields
from typing import TypeAlias, cast

import generic_ir as ir
from ast_nodes import (
    BuiltinType, ClassType, FunctionDecl, GenericParameter, MethodSignature,
    PointerType, Type, TypeRef, UnionType,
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
type FunctionInstance = tuple[FunctionDecl, tuple[Type, ...]]
type Operand[T: (TypeRef, Type)] = (
    T | ir.FieldOffset[T] | list[Operand[T]] | tuple[Operand[T], ...]
    | ir.Label | FunctionDecl | MethodSignature | str | int | None
)


@dataclass
class LoweredFunction:
    declaration: FunctionDecl
    type_arguments: tuple[Type, ...]
    parameter_types: tuple[Type, ...]
    return_type: Type
    instructions: list[ir.ConcreteInstruction]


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


def specialize_function(fn: FunctionDecl, args: tuple[Type, ...],
                        code: list[ir.GenericInstruction]) -> LoweredFunction:
    bindings: dict[GenericParameter, Type] = {}
    for name, actual in zip(fn.type_parameters, args, strict=True):
        parameter = resolve_type_reference(fn, TypeRef(name))
        if not isinstance(parameter, GenericParameter):
            raise fn.error(f"Expected a generic parameter for '{name}'")
        bindings[parameter] = actual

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
            instructions.append(constructor(span=op.span, **{
                field.name: operand(getattr(op, field.name)) for field in fields(op) if field.name != "span"
            }))
    return LoweredFunction(fn, args, tuple(resolve(p.type) for p in fn.parameters),
                           resolve(function_result(fn)), instructions)


def _callees(code: list[ir.ConcreteInstruction]) -> Iterator[FunctionInstance]:
    for op in code:
        match op:
            case ir.PushFunctionReference(FunctionDecl() as fn, _, args):
                yield fn, args
                continue
            case ir.PushFunctionReference(MethodSignature(name), [owner, *_]):
                if isinstance(owner, PointerType):
                    owner = owner.pointsTo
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
            yield method, tuple(owner.arguments)


# Python's id() for a FunctionDecl.
FunctionDeclId: TypeAlias = int


def lower_program(main: FunctionDecl) -> list[LoweredFunction]:
    """Return reachable instances in FIFO order, including bodyless builtins."""
    if main.type_parameters:
        raise main.error("main cannot be generic")

    queue: deque[FunctionInstance] = deque()
    seen: set[tuple[FunctionDeclId, tuple[TypeKey, ...]]] = set()
    templates: dict[FunctionDeclId, list[ir.GenericInstruction]] = {}
    result: list[LoweredFunction] = []

    def enqueue(fn: FunctionDecl, args: tuple[Type, ...]) -> None:
        try:
            key = (id(fn), tuple(map(_type_key, args)))
        except RecursionError:
            raise fn.error(
                f"Type arguments for '{fn.name}' are nested too deeply. "
                "Check for recursive calls that keep growing the type."
            ) from None
        if key not in seen:
            seen.add(key)
            queue.append((fn, args))

    enqueue(main, ())
    while queue:
        fn, args = queue.popleft()
        fn_id: FunctionDeclId = id(fn)
        if fn_id not in templates:
            templates[fn_id] = generate_block_ir(fn.body)
        instance = specialize_function(fn, args, templates[fn_id])
        result.append(instance)
        for callee, type_arguments in _callees(instance.instructions):
            enqueue(callee, type_arguments)
    return result
