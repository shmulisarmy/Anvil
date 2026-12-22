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
    LoadConstant, PushFunctionReference, ReturnInstruction, Store,
    placeLocalVariableAbsolutePointerOnStack,
)
from type_checker import _is_addressable


def _local_id(scope: Scope, variable: TypedName | VarDecl) -> int:
    while isinstance(scope, Block):
        scope = getattr(scope, "parent_scope", None)
    if isinstance(scope, FunctionDecl):
        return scope.compilation_info.assign_local_id(variable)
    if variable.local_id is None:
        raise ValueError("Local declaration needs an enclosing function or an explicit local_id")
    return variable.local_id


def add_offset_under_deref(instructions: list, offset: AddOffset):
    deref = instructions[-1]
    assert isinstance(deref, DereferenceInstruction)
    deref.type = offset.new_size
    instructions.insert(-1, offset)


def generate_expression_ir(scope: Scope, expression: Expression):
    instrctions = []
    match expression:
        case String() | Integer():
            instrctions.append(LoadConstant(expression.value))
        case CompositeLiteral():
            _, arguments = resolve_literal(scope, expression)
            for arg in arguments:
                instrctions.extend(generate_expression_ir(scope, arg))
        case Binary(left=left, operator=op, right=right):
            instrctions.extend(generate_expression_ir(scope, left))
            right_ir = generate_expression_ir(scope, right)
            if op == "&&":
                false_label, done = Label(), Label()
                instrctions.extend([
                    JumpIfZero(false_label),
                    *right_ir,
                    Jump(done),
                    false_label,
                    LoadConstant(0),
                    done,
                ])
            elif op == "||":
                evaluate_right, done = Label(), Label()
                instrctions.extend([
                    JumpIfZero(evaluate_right),
                    LoadConstant(1),
                    Jump(done),
                    evaluate_right,
                    *right_ir,
                    done,
                ])
            else:
                instrctions.extend(right_ir)
                instrctions.append(BinaryOperation(
                    op, get_expression_type(scope, left), get_expression_type(scope, right)
                ))
        case AddressOf():
            instrctions.extend(generate_expression_ir(scope, expression.value))
            deref = instrctions.pop()
            assert isinstance(deref, DereferenceInstruction)
        case Dereference():
            instrctions.extend(generate_expression_ir(scope, expression.value))
            instrctions.append(DereferenceInstruction(get_expression_type(scope, expression)))
        case Call():
            resolved = resolve_call(scope, expression)
            arguments = resolved.arguments
            if isinstance(resolved.function, MethodSignature):
                # Signature parameters exclude the receiver, unlike concrete methods.
                assert isinstance(expression.callee, FieldAccess)
                arguments = [expression.callee.object, *arguments]

            argument_types = []
            for arg in arguments:
                instrctions.extend(generate_expression_ir(scope, arg))
                argument_types.append(get_expression_type(scope, arg))
            instrctions.append(PushFunctionReference(
                resolved.function, argument_types, tuple(resolved.type_arguments)
            ))
            instrctions.append(CallFunctionWithParamStacSize(argument_types))
        case Identifier():
            declaration_scope, var_ = get_symbol(scope, expression.name)
            if var_.local_id is None:
                _local_id(declaration_scope, var_)
            instrctions.append(placeLocalVariableAbsolutePointerOnStack(var_.local_id))
            instrctions.append(DereferenceInstruction(get_expression_type(scope, expression)))
        case FieldAccess():
            instrctions.extend(generate_expression_ir(scope, expression.object))
            owner, is_pointer = receiver_type(scope, expression.object)
            offset = AddOffset(
                FieldOffset(owner, expression.field),
                get_expression_type(scope, expression),
            )
            if is_pointer:
                instrctions.append(offset)
                instrctions.append(DereferenceInstruction(offset.new_size))
            else:
                add_offset_under_deref(instrctions, offset)
    return instrctions


def generate_block_ir(block: Block):
    instructions = []
    for statement in block.statements:
        instructions.extend(generate_statement_ir(block, statement))
    return instructions


def generate_statement_ir(scope: Scope, statement: Statement):
    match statement:
        case VarDecl(initializer=value):
            local_id = _local_id(scope, statement)
            if value is None:
                if statement.type is None:
                    raise statement.error("Expected a local type or initializer")
                return [DeclareLocal(local_id, statement.type)]
            value_type = get_expression_type(scope, value)
            local_type = statement.type or value_type
            return [
                DeclareLocal(local_id, local_type),
                placeLocalVariableAbsolutePointerOnStack(local_id),
                *generate_expression_ir(scope, value),
                Store(local_type, value_type),
            ]
        case Assignment(target=target, value=value):
            if not _is_addressable(scope, target):
                raise target.error("Assignment target has no address")
            instructions = generate_expression_ir(scope, AddressOf(target))
            instructions.extend(generate_expression_ir(scope, value))
            instructions.append(Store(get_expression_type(scope, target), get_expression_type(scope, value)))
            return instructions
        case While(condition=condition, body=body):
            head, done = Label(), Label()
            return [
                head,
                *generate_expression_ir(scope, condition),
                JumpIfZero(done),
                *generate_block_ir(body),
                Jump(head),
                done,
            ]
        case If():
            done = Label()
            instructions = []
            branches = list(statement.branches())
            for index, (condition, body) in enumerate(branches):
                if condition is None:
                    instructions.extend(generate_block_ir(body))
                    continue
                last = index == len(branches) - 1
                otherwise = done if last else Label()
                instructions.extend(generate_expression_ir(scope, condition))
                instructions.append(JumpIfZero(otherwise))
                instructions.extend(generate_block_ir(body))
                if not last:
                    instructions.extend([Jump(done), otherwise])
            instructions.append(done)
            return instructions
        case Return(value=None):
            return [ReturnInstruction(None)]
        case Return(value=value):
            instructions = generate_expression_ir(scope, value)
            instructions.append(ReturnInstruction(get_expression_type(scope, value)))
            return instructions
        case ExpressionStmt(expression=expression):
            instructions = generate_expression_ir(scope, expression)
            result_type = get_expression_type(scope, expression)
            if expand_type(scope, result_type).name != "void":
                instructions.append(DiscardValue(result_type))
            return instructions
        case _:
            raise NotImplementedError(f"Statement IR for {type(statement).__name__}")
