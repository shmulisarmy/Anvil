from ast_nodes import (
    AddressOf, As, Assignment, Binary, Block, Call, CompositeLiteral, Dereference,
    Expression, ExpressionStmt, FieldAccess, FunctionDecl, Identifier, If, Integer,
    MethodSignature, Return, Scope, Statement, String, TypeRef, TypedName, VarDecl, While,
)
from compile import (
    OPERATORS, expand_type, function_result, get_expression_type, get_symbol, make_type_map,
    method_signature, receiver_type, recursively_map_types, resolve_call, resolve_literal,
)
from generic_ir import (
    AddOffset, AddUnionPadding, BinaryOperation, CallFunctionWithParamStacSize, DangerouslyPullValueOfTypeFromUnion, DeclareLocal,
    DereferenceInstruction, DiscardValue, FieldOffset, Jump, JumpIfZero, Label,
    LoadConstant, PushFunctionReference, PushMethodReference, ReturnInstruction, Store,
    placeLocalVariableAbsolutePointerOnStack,
)
from type_checker import TypeAssignability, _check_type_assignability, _function, _is_addressable


def _local_id(scope: Scope, variable: TypedName | VarDecl) -> int:
    owner: Scope | None = scope
    while isinstance(owner, Block):
        owner = getattr(owner, "parent_scope", None)
    if isinstance(owner, FunctionDecl):
        return owner.compilation_info.assign_local_id(variable)
    if variable.local_id is None:
        raise ValueError("Local declaration needs an enclosing function or an explicit local_id")
    return variable.local_id


def add_offset_under_deref(instructions: list, offset: AddOffset):
    deref = instructions[-1]
    assert isinstance(deref, DereferenceInstruction)
    deref.type = offset.new_size
    deref.span = offset.span
    instructions.insert(-1, offset)


def generate_expression_ir(scope: Scope, expression: Expression, type_being_assigned_to: TypeRef):
    expression_type = get_expression_type(scope, expression)
    instructions = []
    span = expression.span
    match expression:
        case String() | Integer():
            instructions.append(LoadConstant(expression.value, span=span))
        case CompositeLiteral():
            cls, arguments = resolve_literal(scope, expression)
            bindings = make_type_map(cls.type_parameters, expression_type.arguments)
            for field, arg in zip(cls.fields, arguments, strict=True):
                field_type = recursively_map_types(field.type, bindings)
                instructions.extend(generate_expression_ir(scope, arg, field_type))
        case As(value, target_type):
            inner_value_type = get_expression_type(scope, value)
            try:
                only_inner_is_union = _check_type_assignability(scope, expression, target_type, inner_value_type) == TypeAssignability.WithUnionPadding
            except:
                only_inner_is_union = False
            if only_inner_is_union:
                instructions.extend(generate_expression_ir(scope, value, inner_value_type))
                instructions.append(DangerouslyPullValueOfTypeFromUnion(
                    inner_value_type,
                    expression_type,
                    span=span,
                ))
            else:
                instructions.extend(generate_expression_ir(scope, value, target_type))
        case Binary(left=left, operator=op, right=right):
            if op in ("&&", "||"):
                left_type = right_type = TypeRef("bool")
            else:
                left_type = get_expression_type(scope, left)
                method = method_signature(scope, left_type, OPERATORS[op])
                assert method is not None
                right_type = method.parameters[0].type
            instructions.extend(generate_expression_ir(scope, left, left_type))
            right_ir = generate_expression_ir(scope, right, right_type)
            if op == "&&":
                false_label, done = Label(span=span), Label(span=span)
                instructions.extend([
                    JumpIfZero(false_label, span=left.span),
                    *right_ir,
                    Jump(done, span=span),
                    false_label,
                    LoadConstant(0, span=span),
                    done,
                ])
            elif op == "||":
                evaluate_right, done = Label(span=span), Label(span=span)
                instructions.extend([
                    JumpIfZero(evaluate_right, span=left.span),
                    LoadConstant(1, span=span),
                    Jump(done, span=span),
                    evaluate_right,
                    *right_ir,
                    done,
                ])
            else:
                instructions.extend(right_ir)
                instructions.append(BinaryOperation(
                    op, left_type, right_type, span=span
                ))
        case AddressOf():
            instructions.extend(generate_expression_ir(scope, expression.value, expression_type.arguments[0]))
            deref = instructions.pop()
            assert isinstance(deref, DereferenceInstruction)
        case Dereference():
            pointer_type = get_expression_type(scope, expression.value)
            instructions.extend(generate_expression_ir(scope, expression.value, pointer_type))
            instructions.append(DereferenceInstruction(expression_type, span=span))
        case Call():
            resolved = resolve_call(scope, expression)
            func = resolved.function
            argument_types = []
            if isinstance(func, MethodSignature):
                # Signature parameters exclude the receiver, unlike concrete methods.
                receiver = resolved.signature_receiver
                assert receiver is not None
                receiver_ref = get_expression_type(scope, receiver)
                instructions.extend(generate_expression_ir(scope, receiver, receiver_ref))
                argument_types.append(receiver_ref)
                bindings = {}
            else:
                bindings = make_type_map(func.type_parameters, resolved.type_arguments)

            for arg, param in zip(resolved.arguments, func.parameters, strict=True):
                param_type = recursively_map_types(param.type, bindings)
                instructions.extend(generate_expression_ir(scope, arg, param_type))
                argument_types.append(param_type)
            type_arguments = tuple(resolved.type_arguments)
            if isinstance(resolved.function, MethodSignature):
                instructions.append(PushMethodReference(
                    resolved.function, type_arguments, argument_types[0], span=expression.callee.span
                ))
            else:
                instructions.append(PushFunctionReference(
                    resolved.function, type_arguments, span=expression.callee.span
                ))
            instructions.append(CallFunctionWithParamStacSize(argument_types, span=span))
        case Identifier():
            declaration_scope, var_ = get_symbol(scope, expression.name)
            if not isinstance(var_, (TypedName, VarDecl)):
                raise expression.error("Expected a variable or parameter")
            local_id = _local_id(declaration_scope, var_)
            instructions.append(placeLocalVariableAbsolutePointerOnStack(local_id, span=span))
            instructions.append(DereferenceInstruction(expression_type, span=span))
        case FieldAccess():
            object_type = get_expression_type(scope, expression.object)
            instructions.extend(generate_expression_ir(scope, expression.object, object_type))
            owner, is_pointer = receiver_type(scope, expression.object)
            offset = AddOffset(
                FieldOffset(owner, expression.field),
                expression_type, span=span,
            )
            if is_pointer:
                instructions.append(offset)
                instructions.append(DereferenceInstruction(offset.new_size, span=span))
            else:
                add_offset_under_deref(instructions, offset)

    assignment = _check_type_assignability(scope, expression, expression_type, type_being_assigned_to)
    if assignment == TypeAssignability.WithUnionPadding:
        instructions.insert(0, LoadConstant(expression_type, span=span))
        instructions.append(AddUnionPadding(type_being_assigned_to, expression_type, span=span))
    return instructions


def generate_block_ir(block: Block):
    instructions = []
    for statement in block.statements:
        instructions.extend(generate_statement_ir(block, statement))
    return instructions


def generate_statement_ir(scope: Scope, statement: Statement):
    span = statement.span
    match statement:
        case VarDecl(initializer=value):
            local_id = _local_id(scope, statement)
            if value is None:
                if statement.type is None:
                    raise statement.error("Expected a local type or initializer")
                return [DeclareLocal(local_id, statement.type, span=span)]
            local_type = statement.type or get_expression_type(scope, value)
            return [
                DeclareLocal(local_id, local_type, span=span),
                placeLocalVariableAbsolutePointerOnStack(local_id, span=span),
                *generate_expression_ir(scope, value, local_type),
                Store(local_type, local_type, span=span),
            ]
        case Assignment(target=target, value=value):
            if not _is_addressable(scope, target):
                raise target.error("Assignment target has no address")
            target_type = get_expression_type(scope, target)
            address = AddressOf(target, span=target.span)
            instructions = generate_expression_ir(scope, address, TypeRef("pointer", [target_type]))
            instructions.extend(generate_expression_ir(scope, value, target_type))
            instructions.append(Store(target_type, target_type, span=span))
            return instructions
        case While(condition=condition, body=body):
            head, done = Label(span=span), Label(span=span)
            return [
                head,
                *generate_expression_ir(scope, condition, TypeRef("bool")),
                JumpIfZero(done, span=condition.span),
                *generate_block_ir(body),
                Jump(head, span=span),
                done,
            ]
        case If():
            done = Label(span=span)
            instructions = []
            branches = list(statement.branches())
            for index, (condition, body) in enumerate(branches):
                if condition is None:
                    instructions.extend(generate_block_ir(body))
                    continue
                last = index == len(branches) - 1
                otherwise = done if last else Label(span=condition.span)
                instructions.extend(generate_expression_ir(scope, condition, TypeRef("bool")))
                instructions.append(JumpIfZero(otherwise, span=condition.span))
                instructions.extend(generate_block_ir(body))
                if not last:
                    instructions.extend([Jump(done, span=span), otherwise])
            instructions.append(done)
            return instructions
        case Return(value=None):
            return [ReturnInstruction(None, span=span)]
        case Return(value=value) if value is not None:
            result_type = function_result(_function(scope))
            instructions = generate_expression_ir(scope, value, result_type)
            instructions.append(ReturnInstruction(result_type, span=span))
            return instructions
        case ExpressionStmt(expression=expression):
            result_type = get_expression_type(scope, expression)
            instructions = generate_expression_ir(scope, expression, result_type)
            if expand_type(scope, result_type).name != "void":
                instructions.append(DiscardValue(result_type, span=span))
            return instructions
        case _:
            raise NotImplementedError(f"Statement IR for {type(statement).__name__}")
