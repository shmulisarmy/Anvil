from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from diagnostics import SourceError, SourceRange


@dataclass
class Node:
    span: SourceRange | None = field(default=None, kw_only=True, repr=False, compare=False)

    def error(self, message: str) -> SourceError:
        return SourceError(message, self.span)


@dataclass
class TypeRef(Node):
    name: str
    arguments: list[TypeRef] = field(default_factory=list)
    infered: bool = field(default=False, compare=False)


@dataclass
class TypedName(Node):
    name: str
    type: TypeRef
    local_id: int | None = field(default=None, kw_only=True, compare=False, repr=False)


@dataclass
class ClassDecl(Node):
    name: str
    constraints: dict[str, TypeRef]
    parameter_symbols: dict[str, GenericParameter] = field(default_factory=dict, init=False, repr=False, compare=False)
    fields: list[TypedName]
    methods: list[FunctionDecl] = field(default_factory=list, kw_only=True)
    parent_scope: Program = field(init=False, repr=False, compare=False)
    generic_paths: dict[str, list[tuple[int, ...]]] | None = None

    @property
    def type_parameters(self) -> list[str]:
        return list(self.constraints)

    @property
    def generic_parameters(self) -> list[str]:
        return self.type_parameters

    def __post_init__(self):
        for method in self.methods:
            method.parent_scope = self

    def get_method(self, name: str) -> FunctionDecl | None:
        return next((method for method in self.methods if method.name == name), None)

    def get_field(self, field_name: str) -> TypedName:
        for field in self.fields:
            if field.name == field_name:
                return field


@dataclass
class Block(Node):
    statements: list[Statement]
    parent_scope: FunctionDecl | Block = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        for statement in self.statements:
            if isinstance(statement, If):
                for _, body in statement.branches():
                    body.parent_scope = self
            elif isinstance(statement, While):
                statement.body.parent_scope = self


@dataclass
class FunctionDeclCompilationInfo:
    next_local_id: int = 0

    def assign_local_id(self, variable: TypedName | VarDecl) -> int:
        if variable.local_id is None:
            variable.local_id = self.next_local_id
        self.next_local_id = max(self.next_local_id, variable.local_id + 1)
        return variable.local_id


@dataclass
class FunctionDecl(Node):
    name: str
    constraints: dict[str, TypeRef]
    parameter_symbols: dict[str, GenericParameter] = field(default_factory=dict, init=False, repr=False, compare=False)
    parameters: list[TypedName]
    return_type: TypeRef | None
    body: Block
    compilation_info: FunctionDeclCompilationInfo = field(
        default_factory=FunctionDeclCompilationInfo, init=False, repr=False, compare=False
    )
    is_builtin: bool = field(default=False, kw_only=True)
    inferring_return: bool = field(default=False, init=False, repr=False, compare=False)
    parent_scope: Program | ClassDecl = field(init=False, repr=False, compare=False)
    generic_paths: dict[str, list[tuple[int, ...]]] | None = None

    @property
    def type_parameters(self) -> list[str]:
        return list(self.constraints)

    @property
    def generic_parameters(self) -> list[str]:
        return self.type_parameters

    def __post_init__(self):
        self.body.parent_scope = self
        for parameter in self.parameters:
            self.compilation_info.assign_local_id(parameter)


@dataclass
class MethodSignature(Node):
    name: str
    parameters: list[TypedName]
    return_type: TypeRef


@dataclass
class InterfaceDecl(Node):
    name: str
    methods: list[MethodSignature]
    parent_scope: Program = field(init=False, repr=False, compare=False)

    def get_method(self, name: str) -> MethodSignature | None:
        return next((method for method in self.methods if method.name == name), None)


@dataclass
class TypeAlias(Node):
    starting: TypeRef
    resolvedTo: TypeRef
    parent_scope: Program = field(init=False, repr=False, compare=False)

    @property
    def name(self) -> str:
        return self.starting.name


@dataclass
class Program(Node):
    declarations: list[ClassDecl | FunctionDecl | InterfaceDecl | TypeAlias]

    def iter_declarations(self):
        for declaration in self.declarations:
            yield declaration
            if isinstance(declaration, ClassDecl):
                yield from declaration.methods

    def get_declaration(self, name: str) -> FunctionDecl | ClassDecl | InterfaceDecl | TypeAlias | None:
        return next((decl for decl in self.declarations if decl.name == name), None)

    def __post_init__(self):
        for declaration in self.declarations:
            declaration.parent_scope = self


@dataclass
class VarDecl(Node):
    name: str
    type: TypeRef | None  # None for :=
    initializer: Expression | None
    local_id: None|int = None


@dataclass
class Return(Node):
    value: Expression | None


@dataclass
class If(Node):
    condition: Expression
    body: Block
    else_ifs: list[tuple[Expression, Block]] = field(default_factory=list)
    else_body: Block | None = None

    def branches(self):
        yield self.condition, self.body
        yield from self.else_ifs
        if self.else_body is not None:
            yield None, self.else_body


@dataclass
class While(Node):
    condition: Expression
    body: Block


@dataclass
class ExpressionStmt(Node):
    expression: Expression


@dataclass
class Assignment(Node):
    target: Identifier | FieldAccess | Dereference
    value: Expression


Statement = VarDecl | Return | If | While | ExpressionStmt | Assignment


@dataclass
class Identifier(Node):
    name: str


@dataclass
class Integer(Node):
    value: int


@dataclass
class String(Node):
    value: str


@dataclass
class AddressOf(Node):
    value: Expression
    implicit: bool = field(default=False, kw_only=True, compare=False, repr=False)


@dataclass
class Dereference(Node):
    value: Expression


@dataclass
class Call(Node):
    callee: Expression
    arguments: list[Argument]
    type_arguments: list[TypeRef] = field(default_factory=list)


@dataclass
class NamedArgument(Node):
    name: str
    value: Expression


# Existing consumers use this name for named entries in class literals.
FieldInitializer = NamedArgument


@dataclass
class CompositeLiteral(Node):
    type: TypeRef
    elements: list[Argument]


@dataclass
class FieldAccess(Node):
    object: Expression
    field: str


@dataclass
class Binary(Node):
    left: Expression
    operator: Literal["+", "-", "*", "/", "%", "<", "<=", ">", ">=", "==", "!=", "&&", "||"]
    right: Expression





#concrete types
@dataclass
class ClassType:
    declaration: ClassDecl
    arguments: list[Type]


@dataclass
class PointerType:
    pointsTo: Type

@dataclass
class UnionType:
    members: list[Type]


@dataclass(eq=False)
class GenericParameter:
    name: str
    constraint: InterfaceDecl

@dataclass
class BuiltinType:
    name: str
INT = BuiltinType("int")
STRING = BuiltinType("string")
BOOL = BuiltinType("bool")
VOID = BuiltinType("void")

builtinTypes = {"int": INT, "string": STRING, "bool": BOOL, "void": VOID}
Type = ClassType | UnionType | PointerType | BuiltinType | GenericParameter
    
#concrete types





Scope = ClassDecl|FunctionDecl|Block|Program
Expression = Identifier | Integer | String | AddressOf | Dereference | Call | CompositeLiteral | FieldAccess | Binary
Argument = Expression | NamedArgument
Declaration = ClassDecl | FunctionDecl | VarDecl | TypedName | InterfaceDecl | TypeAlias | BuiltinType | GenericParameter
