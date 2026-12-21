from collections import defaultdict

from ast_nodes import ClassDecl, FunctionDecl, Program, TypeRef


def find_path_in(type_: TypeRef, type_parameters: list[str], path_so_far: list[int]):
    if type_.name in type_parameters:
        yield type_.name, tuple(path_so_far)
    for i, argument in enumerate(type_.arguments):
        yield from find_path_in(argument, type_parameters, path_so_far + [i])


def declaration_paths(declaration: FunctionDecl | ClassDecl):
    match declaration:
        case FunctionDecl(parameters=items) | ClassDecl(fields=items):
            paths = defaultdict(list)
            for i, item in enumerate(items):
                for name, path in find_path_in(item.type, declaration.type_parameters, [i]):
                    paths[name].append(path)
            return paths


def prepare_generic_paths(program: Program) -> None:
    for declaration in program.iter_declarations():
        if isinstance(declaration, (ClassDecl, FunctionDecl)) and declaration.type_parameters:
            declaration.generic_paths = declaration_paths(declaration)
