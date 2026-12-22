from ast_nodes import (
    BuiltinType, ClassDecl, ClassType, GenericParameter, PointerType,
    Scope, Type, TypeAlias, TypeRef, UnionType, builtinTypes,
)
from compile import get_symbol


def resolve_type_reference(scope: Scope, typeReference: TypeRef,
                           bindings: dict[GenericParameter, Type] | None = None) -> Type:
    name = typeReference.name
    arguments = typeReference.arguments

    if name == "pointer":
        if len(arguments) != 1:
            raise typeReference.error("Expected one type argument for pointer")
        return PointerType(resolve_type_reference(scope, arguments[0], bindings))

    if name == "union":
        members = []
        for argument in arguments:
            resolved = resolve_type_reference(scope, argument, bindings)
            if isinstance(resolved, UnionType):
                members.extend(resolved.members)
            else:
                members.append(resolved)
        return UnionType(members)

    if name in builtinTypes:
        return builtinTypes[name]

    declaration_scope, symbol = get_symbol(scope, name, typeReference)
    match symbol:
        case TypeAlias():
            if symbol.starting.arguments:
                raise typeReference.error("Generic type aliases are not supported yet")
            return resolve_type_reference(declaration_scope, symbol.resolvedTo, bindings)
        case ClassDecl():
            return ClassType(symbol, [resolve_type_reference(scope, arg, bindings) for arg in arguments])
        case GenericParameter() if bindings is not None:
            if symbol not in bindings:
                raise typeReference.error(f"Missing concrete type for '{name}'")
            return bindings[symbol]
        case BuiltinType() | GenericParameter():
            return symbol
        case _:
            raise typeReference.error(f"'{name}' is not a concrete type")
