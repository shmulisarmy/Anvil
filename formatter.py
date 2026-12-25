"""Render compiler AST nodes as source, with optional ANSI highlighting."""

import json

import ast_nodes as ast
from parser import PRECEDENCE


CAST = max(PRECEDENCE.values()) + 1
PREFIX = CAST + 1
POSTFIX = PREFIX + 1


class Formatter:
    def __init__(self, color: bool = False):
        self.color = color

    def paint(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def keyword(self, text):
        return self.paint(text, "1;35")

    def type_ref(self, ref):
        return self.paint(ref.name, "36") + self.type_args(ref.arguments)

    def type_args(self, args):
        return "[" + ", ".join(map(self.type_ref, args)) + "]" if args else ""

    def arguments(self, args):
        return ", ".join(self.expression(arg) for arg in args)

    def expression(self, expr: ast.Expression | ast.NamedArgument, minimum: int = 0,
                   *, condition: bool = False) -> str:
        match expr:
            case ast.Identifier(name):
                return name
            case ast.Integer(value):
                return self.paint(str(value), "33")
            case ast.String(value):
                return self.paint(json.dumps(value, ensure_ascii=False), "32")
            case ast.NamedArgument(name, value):
                return f"{name}: {self.expression(value)}"
            case ast.CompositeLiteral(ref, elements):
                text = self.type_ref(ref) + "{" + self.arguments(elements) + "}"
                return f"({text})" if condition else text
            case ast.FieldAccess(obj, field):
                return self.expression(obj, POSTFIX, condition=condition) + "." + field
            case ast.Call(callee, args, types):
                name = self.expression(callee, POSTFIX, condition=condition)
                if isinstance(callee, ast.Identifier):
                    name = self.paint(name, "1;34")
                return f"{name}{self.type_args(types)}({self.arguments(args)})"
            case ast.AddressOf(value) | ast.Dereference(value):
                op = "&" if isinstance(expr, ast.AddressOf) else "*"
                operand = self.expression(value, PREFIX, condition=condition)
                if op == "&" and isinstance(value, ast.AddressOf):
                    operand = f"({operand})"  # Avoid the && token.
                text = op + operand
                return f"({text})" if minimum > PREFIX else text
            case ast.As(value, target_type):
                operand = self.expression(value, CAST, condition=condition)
                text = f"{operand} {self.keyword('as')} {self.type_ref(target_type)}"
                return f"({text})" if minimum > CAST else text
            case ast.Binary(left, op, right):
                priority = PRECEDENCE[op]
                lhs = self.expression(left, priority, condition=condition)
                rhs = self.expression(right, priority + 1, condition=condition)
                text = f"{lhs} {op} {rhs}"
                return f"({text})" if priority < minimum else text
            case _:
                raise TypeError(f"Unsupported expression: {type(expr).__name__}")

    def block(self, items, depth):
        if not items:
            return "{}"
        lines = []
        for item in items:
            if lines and isinstance(item, ast.FunctionDecl):
                lines.append("")
            lines.append(self.format(item, depth + 1))
        body = "\n".join(lines)
        return "{\n" + body + "\n" + "    " * depth + "}"

    def constraints(self, decl, inherited=()):
        items = [f"{self.paint(name, '36')}: {self.type_ref(bound)}"
                 for name, bound in decl.constraints.items() if name not in inherited]
        return "[" + ", ".join(items) + "]" if items else ""

    def signature(self, decl):
        params = decl.parameters
        generics = ""
        if isinstance(decl, ast.FunctionDecl):
            owner = getattr(decl, "parent_scope", None)
            if isinstance(owner, ast.ClassDecl):
                params = params[1:]  # Implicit this
                generics = self.constraints(decl, owner.constraints)
            else:
                generics = self.constraints(decl)
        args = ", ".join(self.format(param) for param in params)
        text = self.paint(decl.name, "1;34") + generics + f"({args})"
        result = decl.return_type
        if result and not result.infered and (result.name != "void" or result.span):
            text += " " + self.type_ref(result)
        return text

    def format(self, node: ast.Node, depth: int = 0) -> str:
        indent = "    " * depth
        match node:
            case ast.Program(declarations):
                return "\n\n".join(self.format(d, depth) for d in declarations)
            case ast.TypeAlias(start, target):
                text = f"{self.keyword('type')} {self.type_ref(start)} = {self.type_ref(target)}"
            case ast.ClassDecl() | ast.InterfaceDecl():
                if isinstance(node, ast.ClassDecl):
                    header = self.keyword("class") + " " + self.paint(node.name, "36") + self.constraints(node)
                    members = [*node.fields, *node.methods]
                else:
                    header = self.keyword("interface") + " " + self.paint(node.name, "36")
                    members = node.methods
                text = header + " " + self.block(members, depth)
            case ast.FunctionDecl():
                text = self.signature(node)
                if not isinstance(getattr(node, "parent_scope", None), ast.ClassDecl):
                    text = self.keyword("function") + " " + text
                if node.is_builtin:
                    text += " { " + self.keyword("!!Builtin") + " }"
                else:
                    text += " " + self.block(node.body.statements, depth)
            case ast.MethodSignature():
                text = self.signature(node)
            case ast.TypedName(name, ref):
                text = name + " " + self.type_ref(ref)
            case ast.Block(statements):
                text = self.block(statements, depth)
            case ast.While(condition, body):
                text = " ".join([self.keyword("while"), self.expression(condition, condition=True),
                                 self.block(body.statements, depth)])
            case ast.If():
                parts = []
                for condition, body in node.branches():
                    if parts:
                        parts.append(self.keyword("else"))
                    if condition is not None:
                        parts.append(self.keyword("if"))
                        parts.append(self.expression(condition, condition=True))
                    parts.append(self.block(body.statements, depth))
                text = " ".join(parts)
            case ast.VarDecl(name, ref, value):
                if ref is None or ref.infered:
                    text = name + " := " + self.expression(value)
                else:
                    text = name + " " + self.type_ref(ref)
                    if value is not None:
                        text += " = " + self.expression(value)
            case ast.Assignment(target, value):
                text = self.expression(target) + " = " + self.expression(value)
            case ast.Return(value):
                text = self.keyword("return")
                if value is not None:
                    text += " " + self.expression(value)
            case ast.ExpressionStmt(expr):
                text = self.expression(expr)
            case ast.TypeRef():
                text = self.type_ref(node)
            case _:
                text = self.expression(node)
        return indent + text
