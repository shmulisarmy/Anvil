from ast_nodes import (
    AddressOf, Assignment, Binary, Block, Call, CompositeLiteral, Dereference,
    Expression, ExpressionStmt, FieldAccess, FunctionDecl, Identifier, If, Integer,
    MethodSignature, Return, Scope, Statement, String, TypedName, VarDecl, While,
)
from compile import (
    expand_type, get_expression_type, get_symbol, receiver_type, resolve_call, resolve_literal,
)
from generic_ir import (
    AddOffset, BinaryOperation, CallFunctionWithParamStacSize, DeclareLocal,
    DereferenceInstruction, DiscardValue, FieldOffset, Jump, JumpIfZero, Label,
    LoadConstant, PushFunctionReference, PushMethodReference, ReturnInstruction, Store,
    placeLocalVariableAbsolutePointerOnStack,
)
from type_checker import _is_addressable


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


def generate_expression_ir(scope: Scope, expression: Expression):
    instructions = []
    span = expression.span
    match expression:
        case String() | Integer():
            instructions.append(LoadConstant(expression.value, span=span))
        case CompositeLiteral():
            _, arguments = resolve_literal(scope, expression)
            for arg in arguments:
                instructions.extend(generate_expression_ir(scope, arg))
        case Binary(left=left, operator=op, right=right):
            instructions.extend(generate_expression_ir(scope, left))
            right_ir = generate_expression_ir(scope, right)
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
                    op, get_expression_type(scope, left), get_expression_type(scope, right), span=span
                ))
        case AddressOf():
            instructions.extend(generate_expression_ir(scope, expression.value))
            deref = instructions.pop()
            assert isinstance(deref, DereferenceInstruction)
        case Dereference():
            instructions.extend(generate_expression_ir(scope, expression.value))
            instructions.append(DereferenceInstruction(get_expression_type(scope, expression), span=span))
        case Call():
            resolved = resolve_call(scope, expression)
            arguments = resolved.arguments
            if isinstance(resolved.function, MethodSignature):
                # Signature parameters exclude the receiver, unlike concrete methods.
                assert isinstance(expression.callee, FieldAccess)
                arguments = [expression.callee.object, *arguments]

            argument_types = []
            for arg in arguments:
                instructions.extend(generate_expression_ir(scope, arg))
                argument_types.append(get_expression_type(scope, arg))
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
            instructions.append(DereferenceInstruction(get_expression_type(scope, expression), span=span))
        case FieldAccess():
            instructions.extend(generate_expression_ir(scope, expression.object))
            owner, is_pointer = receiver_type(scope, expression.object)
            offset = AddOffset(
                FieldOffset(owner, expression.field),
                get_expression_type(scope, expression), span=span,
            )
            if is_pointer:
                instructions.append(offset)
                instructions.append(DereferenceInstruction(offset.new_size, span=span))
            else:
                add_offset_under_deref(instructions, offset)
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
            value_type = get_expression_type(scope, value)
            local_type = statement.type or value_type
            return [
                DeclareLocal(local_id, local_type, span=span),
                placeLocalVariableAbsolutePointerOnStack(local_id, span=span),
                *generate_expression_ir(scope, value),
                Store(local_type, value_type, span=span),
            ]
        case Assignment(target=target, value=value):
            if not _is_addressable(scope, target):
                raise target.error("Assignment target has no address")
            instructions = generate_expression_ir(scope, AddressOf(target, span=target.span))
            instructions.extend(generate_expression_ir(scope, value))
            instructions.append(Store(get_expression_type(scope, target), get_expression_type(scope, value), span=span))
            return instructions
        case While(condition=condition, body=body):
            head, done = Label(span=span), Label(span=span)
            return [
                head,
                *generate_expression_ir(scope, condition),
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
                instructions.extend(generate_expression_ir(scope, condition))
                instructions.append(JumpIfZero(otherwise, span=condition.span))
                instructions.extend(generate_block_ir(body))
                if not last:
                    instructions.extend([Jump(done, span=span), otherwise])
            instructions.append(done)
            return instructions
        case Return(value=None):
            return [ReturnInstruction(None, span=span)]
        case Return(value=value) if value is not None:
            instructions = generate_expression_ir(scope, value)
            instructions.append(ReturnInstruction(get_expression_type(scope, value), span=span))
            return instructions
        case ExpressionStmt(expression=expression):
            instructions = generate_expression_ir(scope, expression)
            result_type = get_expression_type(scope, expression)
            if expand_type(scope, result_type).name != "void":
                instructions.append(DiscardValue(result_type, span=span))
            return instructions
        case _:
            raise NotImplementedError(f"Statement IR for {type(statement).__name__}")
