from dataclasses import replace
from enum import Enum, auto

from ast_nodes import (
    AddressOf, Assignment, Binary, Block, Call, ClassDecl, CompositeLiteral, Expression,
    Dereference, ExpressionStmt, FieldAccess, FunctionDecl, Identifier,
    If, InterfaceDecl, MethodSignature, Node, Scope, Program, Return, Statement, Type, TypeAlias, TypeRef, UnionType, VarDecl, While,
)
from compiler_tools import resolve_type_reference
from pre_compile import prepare_generic_paths
from diagnostics import SourceError
from compile import (
    call_return_type, resolve_call, resolve_literal, get_expression_type, receiver_type,
    OPERATORS, COMPARISONS, COMPARISON_METHODS, method_signature, specialize, interface_for, function_result,
    bound_for, program_of, make_type_map, recursively_map_types,
)


def _signature_types(scope: Scope, method: MethodSignature) -> tuple[list[Type], Type]:
    parameters = [resolve_type_reference(scope, p.type) for p in method.parameters]
    return parameters, resolve_type_reference(scope, method.return_type)


def _require_interface(scope: Scope, actual: TypeRef, bound: TypeRef, site: Node) -> None:
    interface = interface_for(scope, bound)
    for method in interface.methods:
        required = specialize(method, {"Self": actual})
        found = method_signature(scope, actual, method.name)
        if found is None or _signature_types(scope, found) != _signature_types(scope, required):
            params = ", ".join(_type_name(p.type) for p in required.parameters)
            signature = f"{method.name}({params}) {_type_name(required.return_type)}"
            raise site.error(f"{_type_name(actual)} does not satisfy {bound.name}: expected {signature}")


def _check_type(scope: Scope, type_ref: TypeRef, site: Node) -> None:
    for argument in type_ref.arguments:
        _check_type(scope, argument, site)
    cls = program_of(scope).get_declaration(type_ref.name)
    if not isinstance(cls, ClassDecl) or bound_for(scope, type_ref.name):
        return
    if len(cls.constraints) != len(type_ref.arguments):
        raise site.error(f"Expected {len(cls.constraints)} type arguments for {cls.name}")
    for actual, bound in zip(type_ref.arguments, cls.constraints.values()):
        _require_interface(scope, actual, bound, site)


def _check_operator_signature(method: FunctionDecl | MethodSignature, owner: TypeRef) -> None:
    if method.name not in OPERATORS.values():
        return
    params = method.parameters[1:] if isinstance(method, FunctionDecl) else method.parameters
    if len(params) != 1:
        raise method.error(f"Expected one operand for {method.name}")
    expected = TypeRef("bool") if method.name in COMPARISON_METHODS else owner
    if method.return_type != expected:
        raise method.error(f"Expected {method.name} to return {_type_name(expected)}")


def block_always_returns(block: Block) -> bool:
    # A while body may execute zero times, even if every path inside it returns.
    for statement in block.statements:
        if isinstance(statement, Return):
            return True
        if isinstance(statement, If) and statement.else_body is not None:
            if all(block_always_returns(body) for _, body in statement.branches()):
                return True
    return False


def check_return_paths(function: FunctionDecl) -> None:
    if function.is_builtin:
        return
    result = function_result(function)
    if result == TypeRef("void"):
        return
    if not block_always_returns(function.body):
        site = result if result.span and not result.infered else function.body
        raise site.error(f"Not all paths in '{function.name}' return a value of type {_type_name(result)}")


def check_program(program: Program, errors: list[SourceError] | None = None) -> None:
    prepare_generic_paths(program)
    for decl in program.iter_declarations():
        match decl:
            case TypeAlias():
                continue
            case InterfaceDecl():
                if decl.name == "any" and decl.methods:
                    raise decl.error("The 'any' interface must be empty")
                seen = set()
                for method in decl.methods:
                    if method.name in seen:
                        raise method.error(f"Duplicate interface method '{method.name}'")
                    seen.add(method.name)
                    for param in method.parameters:
                        _check_type(program, param.type, param.type)
                    _check_type(program, method.return_type, method.return_type)
                    _check_operator_signature(method, TypeRef("Self"))
            case ClassDecl():
                _check_constraints(decl)
                for field in decl.fields:
                    _check_type(decl, field.type, field.type)
            case FunctionDecl():
                _check_constraints(decl)
                for param in decl.parameters:
                    _check_type(decl, param.type, param.type)
                result = function_result(decl)
                _check_type(decl, result, result)
                if isinstance(decl.parent_scope, ClassDecl):
                    _check_operator_signature(decl, decl.parameters[0].type)
                check_block(decl.body, errors)
                try:
                    check_return_paths(decl)
                except SourceError as error:
                    if errors is None:
                        raise
                    errors.append(error)


def _check_constraints(decl: ClassDecl | FunctionDecl) -> None:
    for constraint in decl.constraints.values():
        interface_for(decl, constraint)


def check_block(block: Block, errors: list[SourceError] | None = None) -> None:
    for statement in block.statements:
        try:
            check_statement(block, statement, errors)
        except SourceError as error:
            if errors is None:
                raise
            errors.append(error)


def _type_name(t: TypeRef) -> str:
    if not t.arguments:
        return t.name
    return f"{t.name}[{', '.join(map(_type_name, t.arguments))}]"




class TypeAssignability(Enum):
    AsIs = auto()
    WithUnionPadding = auto()


def _check_type_assignability(scope: Scope, value: Expression, actual: TypeRef, expected: TypeRef, *, field_name: str | None = None) -> TypeAssignability:
    resolved_expected_type = resolve_type_reference(scope, expected)
    resolved_actual_type = resolve_type_reference(scope, actual)

    if resolved_actual_type == resolved_expected_type:
        return TypeAssignability.AsIs
    if isinstance(resolved_expected_type, UnionType):
        # if isinstance(resolved_actual_type, UnionType):
        #     if all(member in resolved_expected_type.members for member in resolved_actual_type.members):
        #         return
        #     detail = f" for field '{field_name}'" if field_name else ""
        #     print("resolved_expected_type.members:")
        #     for mem in resolved_expected_type.members:
        #         print(f"{mem=}\n")
        #     for member in resolved_actual_type.members:
        #         print(f"{member = }\n")
        #         print(f"{member in resolved_expected_type.members = }\n")
        #     raise
            # raise value.error(f"Cannot assign {_type_name(actual)} to {_type_name(expected)}{detail}: not all source types are allowed")
        if resolved_actual_type not in resolved_expected_type.members:
                detail = f" for field '{field_name}'" if field_name else ""
                raise value.error(f"{_type_name(actual)}{detail} is not a member of union {_type_name(expected)}")
        return TypeAssignability.WithUnionPadding
    else:
        if resolved_actual_type != resolved_expected_type:
            detail = f" for field '{field_name}'" if field_name else ""
            raise value.error(f"Expected {_type_name(expected)}, got {_type_name(actual)}{detail}")
    return TypeAssignability.AsIs



    

def _check_binary(scope: Block, expr: Binary) -> TypeRef:
    left = check_expression(scope, expr.left)
    right = check_expression(scope, expr.right)
    op = expr.operator
    if op in ("&&", "||"):
        _check_type_assignability(scope, expr.left, left, TypeRef("bool"))
        _check_type_assignability(scope, expr.right, right, TypeRef("bool"))
        return TypeRef("bool")

    method = method_signature(scope, left, OPERATORS[op])
    if method is None or len(method.parameters) != 1:
        raise expr.error(f"Unsupported operator '{op}' for {_type_name(left)}")
    _check_type_assignability(scope, expr.right, right, method.parameters[0].type)
    return TypeRef("bool") if op in COMPARISONS else left


def _check_call(scope: Block, call: Call) -> TypeRef:
    resolved = resolve_call(scope, call)
    func = resolved.function
    if isinstance(func, MethodSignature):
        assert resolved.signature_receiver is not None
        check_expression(scope, resolved.signature_receiver)
        bindings = {}
    else:
        bindings = make_type_map(func.type_parameters, resolved.type_arguments)
        for name, actual in bindings.items():
            _check_type(scope, actual, call)
            _require_interface(scope, actual, func.constraints[name], call)
    for argument, parameter in zip(resolved.arguments, func.parameters):
        actual = check_expression(scope, argument)
        _check_type_assignability(scope, argument, actual, recursively_map_types(parameter.type, bindings))
    return call_return_type(resolved)


def _is_addressable(scope: Scope, value: Expression) -> bool:
    if isinstance(value, FieldAccess):
        # A pointer receiver denotes storage even when returned by a call.
        _, is_pointer = receiver_type(scope, value.object)
        return is_pointer or _is_addressable(scope, value.object)
    return isinstance(value, (Identifier, Dereference))


def check_expression(scope: Block, expression: Expression) -> TypeRef:
    match expression:
        case Binary():
            return _check_binary(scope, expression)
        case Call():
            return _check_call(scope, expression)
        case AddressOf(value=value):
            if not _is_addressable(scope, value):
                raise expression.error("Cannot take address of expression: expected a variable, addressable field, or dereference")
            value_type = check_expression(scope, value)
            return TypeRef("pointer", [value_type])
        case FieldAccess(object=obj):
            check_expression(scope, obj)
            if not _is_addressable(scope, expression):
                raise expression.error(f"Cannot access field '{expression.field}' on a temporary value. Store it in a variable first.")
        case Dereference(value=obj):
            check_expression(scope, obj)
        case CompositeLiteral():
            cls, arguments = resolve_literal(scope, expression)
            literal_type = expression.type
            _check_type(scope, literal_type, literal_type)
            type_map = make_type_map(cls.type_parameters, literal_type.arguments)
            for field_decl, value in zip(cls.fields, arguments):
                actual = check_expression(scope, value)
                expected = recursively_map_types(field_decl.type, type_map)
                _check_type_assignability(scope, value, actual, expected, field_name=field_decl.name)
            return literal_type
    return get_expression_type(scope, expression)


def _function(scope: Block) -> FunctionDecl:
    function = scope.parent_scope
    while isinstance(function, Block):
        function = function.parent_scope
    return function


def check_statement(scope: Block, statement: Statement, errors: list[SourceError] | None = None) -> None:
    if isinstance(statement, VarDecl) and statement.type is not None:
        _check_type(scope, statement.type, statement.type)
    match statement:
        case VarDecl(initializer=None):
            return
        case VarDecl(initializer=value) if value is not None:
            actual = check_expression(scope, value)
            if statement.type is None:
                statement.type = replace(actual, infered=True)
            else:
                _check_type_assignability(scope, value, actual, statement.type)
        case Assignment(target=target, value=value):
            if not isinstance(target, (Identifier, FieldAccess)):
                raise target.error("Expected a variable or field as the assignment target")
            expected = check_expression(scope, target)
            _check_type_assignability(scope, value, check_expression(scope, value), expected)
        case While(condition=condition, body=body):
            _check_type_assignability(scope, condition, check_expression(scope, condition), TypeRef("bool"))
            check_block(body, errors)
        case If():
            for condition, body in statement.branches():
                if condition is not None:
                    _check_type_assignability(scope, condition, check_expression(scope, condition), TypeRef("bool"))
                check_block(body, errors)
        case Return(value=value):
            function = _function(scope)
            if function.return_type is None:
                raise statement.error(f"Unresolved return type for '{function.name}'")
            expected = function.return_type
            if value is not None:
                _check_type_assignability(scope, value, check_expression(scope, value), expected)
            elif expected != TypeRef("void"):
                raise statement.error(f"Expected a return value of type {_type_name(expected)}")
        case ExpressionStmt(expression=expression):
            check_expression(scope, expression)
