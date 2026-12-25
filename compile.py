from copy import deepcopy
from pre_compile import declaration_paths
from dataclasses import dataclass, replace
from ast_nodes import As, Dereference, GenericParameter, InterfaceDecl, MethodSignature, AddressOf, NamedArgument, If, Node, Return, Type, TypeAlias, While, builtinTypes
from ast_nodes import Binary, Block, Call, ClassDecl, CompositeLiteral, Declaration, Expression, FieldAccess, FunctionDecl, Identifier, Integer, Program, Scope, String, TypeRef, TypedName, VarDecl




class CannotLightInfer(Exception):
    pass


def infer_variable_type(scope: Scope, v: VarDecl):
    v.type = replace(get_expression_type(scope, v.initializer), infered=True)


def iter_return_statments(block: Block):
    for statement in block.statements:
        match statement:
            case Return():
                yield (block, statement)
            case If():
                for _, body in statement.branches():
                    yield from iter_return_statments(body)
            case While(body=body):
                yield from iter_return_statments(body)


def infer_return_type(func: FunctionDecl):
    for (return_statment_scope, return_statment) in iter_return_statments(func.body):
        if not return_statment.value:
            func.return_type = TypeRef("void", infered=True)
            return  
        try:
            result = get_expression_type(return_statment_scope, return_statment.value, light_type_inference_only=True)
            func.return_type = replace(result, infered=True)
            return
        except CannotLightInfer:
            pass
    
    for (return_statment_scope, return_statment) in iter_return_statments(func.body):
        result = get_expression_type(return_statment_scope, return_statment.value)
        func.return_type = replace(result, infered=True)






def make_type_map(type_parameters: list[str], type_arguments: list[TypeRef]):
    assert len(type_parameters) == len(type_arguments)
    return {param: arg for (param, arg) in zip(type_parameters, type_arguments)}


def recursively_map_types(type_ref: TypeRef, type_map: dict[str, TypeRef]) -> TypeRef:
    if not type_ref.arguments:
        return type_map.get(type_ref.name, type_ref)
    return TypeRef(type_ref.name, [
        recursively_map_types(argument, type_map) for argument in type_ref.arguments
    ])


def get_symbol_from_scope(scope: Scope, name: str) -> Declaration|None:
    if isinstance(scope, FunctionDecl):
        for parameter in scope.parameters:
            if parameter.name == name:
                return parameter
    if isinstance(scope, (FunctionDecl, ClassDecl)) and name in scope.constraints:
        # Methods inherit the class's constraints, but the class owns those parameters.
        if isinstance(scope.parent_scope, ClassDecl) and name in scope.parent_scope.constraints:
            return None
        if name not in scope.parameter_symbols:
            bound = interface_for(scope, scope.constraints[name])
            scope.parameter_symbols[name] = GenericParameter(name, bound)
        return scope.parameter_symbols[name]
    match scope:
        case Block():
            for statement in scope.statements:
                match statement:
                    case VarDecl():
                        if statement.name == name:
                            return statement
        case Program():
            dcl = scope.get_declaration(name)
            return dcl
            



def get_symbol(scope: Scope, name: str, site: Node | None = None) -> tuple[Scope, Declaration]:
    current = scope
    while True:
        dcl = get_symbol_from_scope(current, name)
        if dcl:
            return current, dcl
        if isinstance(current, Program):
            raise (site or scope).error(f"Unknown name '{name}'")
        current = current.parent_scope



def name_to_class(scope: Scope, name: str, site: Node | None = None) -> ClassDecl:
    _, symbol = get_symbol(scope, name, site)
    if isinstance(symbol, GenericParameter):
        raise (site or scope).error(f"Cannot use type parameter '{name}' as a concrete class")
    if not isinstance(symbol, ClassDecl):
        raise (site or scope).error(f"'{name}' is not a class")
    return symbol



def expression_to_function_decl(scope: Scope, expression: Expression) -> FunctionDecl:
    if not isinstance(expression, Identifier):
        raise expression.error("Expected a function name")
    _, symbol = get_symbol(scope, expression.name, expression)
    if not isinstance(symbol, FunctionDecl):
        raise expression.error(f"'{expression.name}' is not a function")
    return symbol





OPERATORS = {
    "+": "__add__", "-": "__sub__", "*": "__mul__", "/": "__div__", "%": "__mod__",
    "==": "__eq__", "!=": "__eq__", "<": "__lt__", "<=": "__le__", ">": "__gt__", ">=": "__ge__",
}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
COMPARISON_METHODS = {OPERATORS[op] for op in COMPARISONS}
BUILTIN_OPERATORS = {
    "int": set(OPERATORS.values()),
    "string": {"__add__", "__eq__"},
    "bool": {"__eq__"},
}


def program_of(scope: Scope) -> Program:
    while not isinstance(scope, Program):
        scope = scope.parent_scope
    return scope


def interface_for(scope: Scope, constraint: TypeRef) -> InterfaceDecl:
    if constraint.name == "any" and not constraint.arguments:
        return InterfaceDecl("any", [])
    interface = program_of(scope).get_declaration(constraint.name)
    if not isinstance(interface, InterfaceDecl) or constraint.arguments:
        raise constraint.error(f"Expected an interface, got '{constraint.name}'")
    return interface


def bound_for(scope: Scope, name: str) -> TypeRef | None:
    while isinstance(scope, Block):
        scope = scope.parent_scope
    if isinstance(scope, (ClassDecl, FunctionDecl)):
        return scope.constraints.get(name)
    return None


def specialize(signature: MethodSignature, bindings: dict[str, TypeRef]) -> MethodSignature:
    params = [replace(p, type=recursively_map_types(p.type, bindings)) for p in signature.parameters]
    return replace(signature, parameters=params, return_type=recursively_map_types(signature.return_type, bindings))


def method_signature(scope: Scope, owner: TypeRef, name: str) -> MethodSignature | None:
    
    owner = expand_type(scope, owner)
    bound = bound_for(scope, owner.name)
    if bound:
        method = interface_for(scope, bound).get_method(name)
        return specialize(method, {"Self": owner}) if method else None
    if name in BUILTIN_OPERATORS.get(owner.name, ()):
        result = TypeRef("bool") if name in COMPARISON_METHODS else owner
        return MethodSignature(name, [TypedName("other", owner)], result)
    cls = program_of(scope).get_declaration(owner.name)
    if not isinstance(cls, ClassDecl):
        return None
    method = cls.get_method(name)
    if not method or method.type_parameters != cls.type_parameters:
        return None
    if len(cls.type_parameters) != len(owner.arguments):
        raise owner.error(f"Expected {len(cls.type_parameters)} type arguments for {owner.name}")
    result = function_result(method)
    signature = MethodSignature(name, method.parameters[1:], result)
    return specialize(signature, make_type_map(cls.type_parameters, owner.arguments))


def ordered_arguments(site: Call | CompositeLiteral, name: str, params: list[TypedName]) -> list[Expression]:
    """Bind source arguments by name or position without reordering the AST."""
    if isinstance(site, CompositeLiteral):
        supplied, noun = site.elements, "field"
    else:
        supplied, noun = site.arguments, "argument"

    positions = {param.name: i for i, param in enumerate(params)}
    values: dict[int, Expression] = {}
    named = False
    for i, arg in enumerate(supplied):
        if isinstance(arg, NamedArgument):
            named = True
            if arg.name not in positions:
                raise arg.error(f"'{name}' has no {noun} '{arg.name}'")
            index = positions[arg.name]
            if index in values:
                raise arg.error(f"Duplicate {noun} '{arg.name}'")
            values[index] = arg.value
        elif named:
            raise arg.error(f"Positional {noun} cannot follow a named {noun}")
        else:
            values[i] = arg

    count = len(params)
    if len(supplied) != count:
        plural = "" if count == 1 else "s"
        if isinstance(site, CompositeLiteral):
            message = f"Expected {count} field initializer{plural} for '{name}'"
        else:
            message = f"Expected {count} argument{plural} for {name}"
        if named and len(supplied) < count:
            missing = ", ".join(p.name for i, p in enumerate(params) if i not in values)
            raise site.error(f"{message}, got {len(supplied)} (missing {missing})")
        raise site.error(f"{message}, got {len(supplied)}")
    return [values[i] for i in range(count)]


def resolve_literal(scope: Scope, literal: CompositeLiteral) -> tuple[ClassDecl, list[Expression]]:
    cls = name_to_class(scope, literal.type.name, literal.type)
    arguments = ordered_arguments(literal, cls.name, cls.fields)
    if cls.type_parameters and not literal.type.arguments:
        literal.type.arguments = infer_type_arguments(scope, arguments, cls)
    if len(literal.type.arguments) != len(cls.type_parameters):
        raise literal.error(f"Expected {len(cls.type_parameters)} type arguments for {cls.name}")
    return cls, arguments


@dataclass
class ResolvedCall:
    function: FunctionDecl | MethodSignature
    arguments: list[Expression]
    type_arguments: list[TypeRef]
    # Only signatures omit this from their parameter list.
    signature_receiver: Expression | None = None


def receiver_type(scope: Scope, receiver: Expression, light_type_inference_only=False) -> tuple[TypeRef, bool]:
    """Return the member owner and whether access goes through a pointer."""
    owner = expand_type(scope, get_expression_type(scope, receiver, light_type_inference_only))
    if owner.name == "pointer" and len(owner.arguments) == 1:
        return expand_type(scope, owner.arguments[0]), True
    return owner, False


def resolve_call(scope: Scope, call: Call, light_type_inference_only=False) -> ResolvedCall:
    receiver_types = []
    if isinstance(call.callee, FieldAccess):
        receiver = call.callee.object
        owner, is_pointer = receiver_type(scope, receiver, light_type_inference_only)
        if is_pointer:
            receiver = Dereference(receiver, span=receiver.span)
        bound = bound_for(scope, owner.name)
        if bound or owner.name in BUILTIN_OPERATORS:
            signature = method_signature(scope, owner, call.callee.field)
            if signature is None:
                kind = f"{owner.name}: {bound.name}" if bound else owner.name
                raise call.callee.error(f"'{kind}' has no method '{call.callee.field}'")
            if call.type_arguments:
                raise call.error(f"Expected 0 type arguments for {signature.name}")
            arguments = ordered_arguments(call, signature.name, signature.parameters)
            return ResolvedCall(signature, arguments, [], signature_receiver=receiver)
        cls = name_to_class(scope, owner.name, receiver)
        func = cls.get_method(call.callee.field)
        if func is None:
            raise call.callee.error(f"'{cls.name}' has no method '{call.callee.field}'")
        if len(owner.arguments) != len(cls.type_parameters):
            raise receiver.error(f"Expected {len(cls.type_parameters)} type arguments for {cls.name}")
        receiver_types = owner.arguments
        arguments = [receiver, *ordered_arguments(call, func.name, func.parameters[1:])]
    else:
        func = expression_to_function_decl(scope, call.callee)
        arguments = ordered_arguments(call, func.name, func.parameters)

    # Only method-local types belong on the source call. Keep resolution repeatable.
    parameters = func.type_parameters[len(receiver_types):]
    if parameters and not call.type_arguments:
        call.type_arguments = infer_type_arguments(scope, arguments, func, parameters)
    if len(call.type_arguments) != len(parameters):
        noun = "type argument" if len(parameters) == 1 else "type arguments"
        raise call.error(f"Expected {len(parameters)} {noun} for {func.name}, got {len(call.type_arguments)}")
    return ResolvedCall(func, arguments, receiver_types + call.type_arguments)


def function_result(func: FunctionDecl, light_type_inference_only=False) -> TypeRef:
    if func.return_type is None:
        if light_type_inference_only:
            raise CannotLightInfer()
        if func.inferring_return:
            raise func.error(f"Cannot infer recursive return type for '{func.name}', declare it explicitly")
        func.inferring_return = True
        try:
            infer_return_type(func)
        finally:
            func.inferring_return = False
        if func.return_type is None:
            func.return_type = TypeRef("void", infered=True)
    return func.return_type


def call_return_type(resolved: ResolvedCall, light_type_inference_only=False) -> TypeRef:
    func = resolved.function
    if isinstance(func, MethodSignature):
        return func.return_type
    result = function_result(func, light_type_inference_only)
    bindings = make_type_map(func.type_parameters, resolved.type_arguments)
    return recursively_map_types(result, bindings)


def get_expression_type(scope: Scope, expression: Expression, light_type_inference_only=False) -> TypeRef:
    match expression:
        case Integer():
            return TypeRef("int")
        case String():
            return TypeRef("string")
        case FieldAccess():
            object_type, _ = receiver_type(scope, expression.object, light_type_inference_only)
            clas: ClassDecl = name_to_class(scope, object_type.name, expression.object)
            field = clas.get_field(expression.field)
            if field is None:
                raise expression.error(f"'{clas.name}' has no field '{expression.field}'")
            type_map = make_type_map(clas.type_parameters, object_type.arguments)
            return recursively_map_types(field.type, type_map)
        case Binary():
            if expression.operator in COMPARISONS or expression.operator in ("&&", "||"):
                return TypeRef("bool")
            left_type = get_expression_type(scope, expression.left, light_type_inference_only)
            return left_type
        case CompositeLiteral():
            resolve_literal(scope, expression)
            return expression.type

        case AddressOf(value=value):
            return TypeRef("pointer", [get_expression_type(scope, value, light_type_inference_only)])
        case Call():
            resolved = resolve_call(scope, expression, light_type_inference_only)
            return call_return_type(resolved, light_type_inference_only)
        case Dereference(value=value):
            value_type = get_expression_type(scope, value, light_type_inference_only)
            pointer = expand_type(scope, value_type)
            if pointer.name != "pointer":
                raise expression.error(f"Cannot dereference '{value_type.name}': expected a pointer")
            if len(pointer.arguments) != 1:
                raise expression.error("Expected one type argument for pointer")
            return pointer.arguments[0]
        case Identifier():
            declaration_scope, v = get_symbol(scope, expression.name, expression)
            if not isinstance(v, (VarDecl, TypedName)):
                raise expression.error(f"Expected a variable or parameter, got '{expression.name}'")
            if not v.type:
                infer_variable_type(declaration_scope, v)
            return v.type
        case As(value, target_type):
            return target_type
        case _:
            raise Exception(f"unhandled {expression}")


def expand_type(scope: Scope, ref: TypeRef) -> TypeRef:
    """Follow aliases until the first type with arguments, leaving its children untouched."""
    seen = set()
    while not ref.arguments and ref.name not in builtinTypes:
        scope, symbol = get_symbol(scope, ref.name, ref)
        if not isinstance(symbol, TypeAlias):
            break
        if symbol.name in seen:
            raise ref.error(f"Circular type alias '{symbol.name}'")
        if symbol.starting.arguments:
            raise ref.error(f"Expected {len(symbol.starting.arguments)} type arguments for {symbol.name}")
        seen.add(symbol.name)
        ref = symbol.resolvedTo
    return ref


def infer_type_arguments(scope: Scope, arguments: list[Expression], func_or_class: FunctionDecl | ClassDecl,
                         parameters: list[str] | None = None) -> list[TypeRef]:
    """Generic paths index declaration-ordered arguments, including any receiver."""
    type_arguments: list[TypeRef] = []
    if func_or_class.generic_paths is None:
        func_or_class.generic_paths = declaration_paths(func_or_class)
    if parameters is None:
        parameters = func_or_class.type_parameters
    for type_parameter in parameters:
        for path in func_or_class.generic_paths[type_parameter]:
            current_type = get_expression_type(scope, arguments[path[0]])
            for position in path[1:]:
                if not current_type.arguments:
                    current_type = expand_type(scope, current_type)
                if position >= len(current_type.arguments):
                    raise arguments[path[0]].error(f"Cannot infer {type_parameter} from {current_type.name}")
                current_type = current_type.arguments[position]
            current_type = deepcopy(current_type)
            current_type.infered = True
            type_arguments.append(current_type)
            break
    return type_arguments