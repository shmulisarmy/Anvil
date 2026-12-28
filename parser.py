from __future__ import annotations

import json
import re
from typing import Callable, NoReturn, TypeVar

import ast_nodes as ast
from diagnostics import SourceError, SourceRange


TOKEN = re.compile(r'[A-Za-z_]\w*|[0-9]+|"(?:[^"\\\n]|\\.)*"|!!Builtin\b|[:=!<>]=|&&|\|\||\n|\S')
KEYWORDS = {"interface", "class", "function", "type", "return", "if", "else", "while", "as"}
PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "==": 3, "!=": 3,
    "<": 4, "<=": 4, ">": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "%": 6,
}
T = TypeVar("T")


class Parser:
    def __init__(self, source: str, filename: str):
        self.source = source
        self.filename = filename
        self.tokens = [(m.group(), m.start()) for m in TOKEN.finditer(source)]
        self.tokens.append(("", len(source)))
        self.index = 0
        self.enclosing_class: ast.TypeRef | None = None

    @property
    def current(self) -> str:
        return self.tokens[self.index][0]

    @property
    def offset(self) -> int:
        return self.tokens[self.index][1]

    def span_from(self, start: int) -> SourceRange:
        token, offset = self.tokens[self.index - 1]
        return SourceRange(self.filename, self.source, start, offset + len(token))

    def error(self, message: str) -> NoReturn:
        end = self.offset + len(self.current.rstrip("\n"))
        raise SourceError(message, SourceRange(self.filename, self.source, self.offset, end))

    def take(self, token: str) -> bool:
        if self.current != token:
            return False
        self.index += 1
        return True

    def expect(self, token: str) -> None:
        if not self.take(token):
            self.error(f"Expected {token!r}")

    def skip_lines(self) -> None:
        while self.take("\n"):
            pass

    def name(self) -> str:
        name = self.current
        if not name.isidentifier() or name in KEYWORDS:
            self.error("Expected a name")
        self.index += 1
        return name

    def comma_list(self, item: Callable[[], T], closing: str) -> list[T]:
        self.skip_lines()
        if closing in (")", "}") and self.take(closing):
            return []
        items = [item()]
        while self.take(","):
            self.skip_lines()
            items.append(item())
        self.skip_lines()
        self.expect(closing)
        return items

    def type_ref(self) -> ast.TypeRef:
        start = self.offset
        name = self.name()
        args = self.comma_list(self.type_ref, "]") if self.take("[") else []
        return self.make_type(name, args, start)

    def make_type(self, name: str, args: list[ast.TypeRef], start: int) -> ast.TypeRef:
        if name == "Self" and self.enclosing_class is not None and not args:
            return ast.TypeRef(self.enclosing_class.name, self.enclosing_class.arguments, span=self.span_from(start))
        return ast.TypeRef(name, args, span=self.span_from(start))

    def typed_name(self, *, parameter: bool = False) -> ast.TypedName:
        start = self.offset
        name = self.name()
        if parameter:
            self.take(":")
        return ast.TypedName(name, self.type_ref(), span=self.span_from(start))

    def braced_items(self, item: Callable[[], T]) -> list[T]:
        self.expect("{")
        self.skip_lines()
        return self.items_until_close(item)

    def items_until_close(self, item: Callable[[], T]) -> list[T]:
        items = []
        while not self.take("}"):
            if not self.current:
                self.error("Expected '}'")
            items.append(item())
            if self.current not in ("\n", "}", ""):
                self.error("Expected a newline or '}'")
            self.skip_lines()
        return items

    def block(self) -> ast.Block:
        start = self.offset
        return ast.Block(self.braced_items(self.statement), span=self.span_from(start))

    def function_body(self) -> tuple[ast.Block, bool]:
        start = self.offset
        self.expect("{")
        self.skip_lines()
        if self.take("!!Builtin"):
            self.skip_lines()
            self.expect("}")
            return ast.Block([], span=self.span_from(start)), True
        statements = self.items_until_close(self.statement)
        return ast.Block(statements, span=self.span_from(start)), False

    def constraints(self) -> dict[str, ast.TypeRef]:
        if not self.take("["):
            return {}
        constraints = {}

        def parameter():
            name = self.name()
            if name in ("Self", "any"):
                self.error(f"Reserved type parameter '{name}'")
            if name in constraints:
                self.error(f"Duplicate type parameter '{name}'")
            if not self.take(":"):
                self.error(f"Expected an interface constraint for '{name}', use '{name}: any' for any type")
            constraints[name] = self.type_ref()

        self.comma_list(parameter, "]")
        return constraints

    @staticmethod
    def check_unique_names(items: list[ast.TypedName] | list[ast.TypeRef], kind: str) -> None:
        seen = set()
        for item in items:
            if item.name in seen:
                raise item.error(f"Duplicate {kind} '{item.name}'")
            seen.add(item.name)

    def parameters(self, *, method: bool) -> list[ast.TypedName]:
        self.expect("(")
        params = self.comma_list(lambda: self.typed_name(parameter=True), ")")
        self.check_unique_names(params, "parameter")
        if method:
            for param in params:
                if param.name == "this":
                    raise param.error("Method already has an implicit 'this' parameter")
        return params

    def interface_method(self) -> ast.MethodSignature:
        start = self.offset
        name = self.name()
        params = self.parameters(method=True)
        result = ast.TypeRef("void") if self.current in ("}", "\n") else self.type_ref()
        return ast.MethodSignature(name, params, result, span=self.span_from(start))

    def function_decl(self, start: int, name: str, types: dict[str, ast.TypeRef],
                      receiver: ast.TypedName | None = None) -> ast.FunctionDecl:
        params = self.parameters(method=receiver is not None)
        if receiver is not None:
            params.insert(0, receiver)
        result = None if self.current == "{" else self.type_ref()
        body, builtin = self.function_body()
        if builtin and result is None:
            result = ast.TypeRef("void", infered=True)
        return ast.FunctionDecl(name, types, params, result, body,
                                is_builtin=builtin, span=self.span_from(start))

    def class_member(self, types: dict[str, ast.TypeRef]) -> ast.TypedName | ast.FunctionDecl:
        if self.tokens[self.index + 1][0] not in ("(", "["):
            return self.typed_name()
        start = self.offset
        name = self.name()
        span = self.span_from(start)
        own_types = self.constraints()
        receiver = ast.TypedName("this", self.make_type("Self", [], start), span=span)
        for param in types.keys() & own_types.keys():
            if types[param] != own_types[param]:
                raise own_types[param].error(f"Cannot change class constraint for '{param}'")
        return self.function_decl(start, name, types | own_types, receiver)

    def type_alias(self, start: int) -> ast.TypeAlias:
        starting = self.type_ref()
        for param in starting.arguments:
            if param.arguments:
                raise param.error("Expected a type parameter name")
            if param.name in ("Self", "any"):
                raise param.error(f"Reserved type parameter '{param.name}'")
        self.check_unique_names(starting.arguments, "type parameter")
        self.expect("=")
        target = self.type_ref()
        return ast.TypeAlias(starting, target, span=self.span_from(start))

    def program(self) -> ast.Program:
        declarations = []
        self.skip_lines()
        while self.current:
            start = self.offset
            if self.take("type"):
                declarations.append(self.type_alias(start))
                self.skip_lines()
                continue
            if self.take("interface"):
                name = self.name()
                methods = self.braced_items(self.interface_method)
                declarations.append(ast.InterfaceDecl(name, methods, span=self.span_from(start)))
                self.skip_lines()
                continue
            is_class = self.take("class")
            if not is_class and not self.take("function"):
                self.error("Expected 'class', 'interface', 'type' or 'function'")
            name = self.name()
            types = self.constraints()
            if is_class:
                self.enclosing_class = ast.TypeRef(name, [ast.TypeRef(t) for t in types])
                members = self.braced_items(lambda: self.class_member(types))
                self.enclosing_class = None
                fields = [m for m in members if isinstance(m, ast.TypedName)]
                self.check_unique_names(fields, "field")
                methods = [m for m in members if isinstance(m, ast.FunctionDecl)]
                declarations.append(ast.ClassDecl(name, types, fields, methods=methods, span=self.span_from(start)))
            else:
                declarations.append(self.function_decl(start, name, types))
            self.skip_lines()
        return ast.Program(declarations, span=SourceRange(self.filename, self.source, 0, len(self.source)))

    def if_statement(self, start: int) -> ast.If:
        condition = self.expression(allow_literal=False)
        body = self.block()
        else_ifs = []
        else_body = None
        while True:
            # Leave the statement separator for items_until_close unless an else follows.
            end = self.index
            self.skip_lines()
            if not self.take("else"):
                self.index = end
                break
            if not self.take("if"):
                else_body = self.block()
                break
            else_ifs.append((self.expression(allow_literal=False), self.block()))
        return ast.If(condition, body, else_ifs, else_body, span=self.span_from(start))

    def statement(self) -> ast.Statement:
        start = self.offset
        if self.take("if"):
            return self.if_statement(start)
        if self.take("while"):
            condition = self.expression(allow_literal=False)
            return ast.While(condition, self.block(), span=self.span_from(start))
        if self.take("return"):
            if self.current in ("\n", "}"):
                return ast.Return(None, span=self.span_from(start))
            return ast.Return(self.expression(), span=self.span_from(start))

        if self.current.isidentifier():
            following = self.tokens[self.index + 1][0]
            if following == ":=" or (following.isidentifier() and following != "as"):
                name = self.name()
                if self.take(":="):
                    return ast.VarDecl(name, None, self.expression(), span=self.span_from(start))
                type_ref = self.type_ref()
                value = self.expression() if self.take("=") else None
                return ast.VarDecl(name, type_ref, value, span=self.span_from(start))
        expression = self.expression()
        if self.current == "=":
            if not isinstance(expression, (ast.Identifier, ast.FieldAccess, ast.Dereference)):
                raise expression.error("Expected a variable, field, or dereference as the assignment target")
            self.expect("=")
            return ast.Assignment(expression, self.expression(), span=self.span_from(start))
        return ast.ExpressionStmt(expression, span=self.span_from(start))

    def argument(self) -> ast.Argument:
        start = self.offset
        if self.current.isidentifier() and self.tokens[self.index + 1][0] == ":":
            name = self.name()
            self.expect(":")
            return ast.NamedArgument(name, self.expression(), span=self.span_from(start))
        return self.expression()

    def expression(self, minimum: int = 1, *, allow_literal: bool = True) -> ast.Expression:
        start = self.offset
        left = self.unary(allow_literal)
        while self.take("as"):
            left = ast.As(left, self.type_ref(), span=self.span_from(start))
        while (priority := PRECEDENCE.get(self.current, 0)) >= minimum:
            operator = self.current
            self.index += 1
            right = self.expression(priority + 1, allow_literal=allow_literal)
            left = ast.Binary(left, operator, right, span=self.span_from(start))
        return left

    def unary(self, allow_literal: bool) -> ast.Expression:
        start = self.offset
        if self.take("&"):
            return ast.AddressOf(self.unary(allow_literal), span=self.span_from(start))
        if self.take("*"):
            return ast.Dereference(self.unary(allow_literal), span=self.span_from(start))
        return self.primary(allow_literal)

    def primary(self, allow_literal: bool) -> ast.Expression:
        start = self.offset
        token = self.current
        value: ast.Expression
        if self.take("("):
            value = self.expression()
            self.expect(")")
        elif token.isdecimal():
            self.index += 1
            value = ast.Integer(int(token), span=self.span_from(start))
        elif token.startswith('"'):
            try:
                decoded = json.loads(token)
            except json.JSONDecodeError as exc:
                self.error(exc.msg)
            self.index += 1
            value = ast.String(decoded, span=self.span_from(start))
        elif token.isidentifier():
            value = ast.Identifier(self.name(), span=self.span_from(start))
        else:
            self.error("Expected an expression")

        while self.current in (".", "[", "(", "{"):
            if self.take("."):
                value = ast.FieldAccess(value, self.name(), span=self.span_from(start))
            else:
                if self.current == "{" and (not allow_literal or not isinstance(value, ast.Identifier)):
                    break
                types = self.comma_list(self.type_ref, "]") if self.take("[") else []
                if isinstance(value, ast.Identifier) and self.current == "{":
                    literal_type = self.make_type(value.name, types, start)
                    self.expect("{")
                    elements = self.comma_list(self.argument, "}")
                    value = ast.CompositeLiteral(literal_type, elements, span=self.span_from(start))
                    continue
                self.expect("(")
                value = ast.Call(value, self.comma_list(self.argument, ")"), types, span=self.span_from(start))
        return value


def parse(source: str, filename: str = "<string>") -> ast.Program:
    return Parser(source, filename).program()
