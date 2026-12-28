
import os
from pathlib import Path
import sys

from ast_nodes import FunctionDecl
from formatter import Formatter
from diagnostics import SourceError
from ir_formatter import format_ir
from linker import link
from lower_ir import lower_program
from parser import parse
from type_checker import check_program
from vm import Vm


def report(error: SourceError) -> None:
    color = sys.stderr.isatty() and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"
    print(error.format(color=color), file=sys.stderr)


try:
    path = Path(__file__).with_name("main.code")
    program = parse(path.read_text(encoding="utf-8"), str(path))
    main = program.get_declaration("main")
    if not isinstance(main, FunctionDecl):
        raise program.error("Expected a main function")

    # Render before checking fills in inferred type arguments.
    color = sys.stdout.isatty() and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"
    output = Formatter(color=color).format(program)
    errors = []
    check_program(program, errors)
    if errors:
        for error in errors:
            report(error)
        raise SystemExit(1)

    lowered = lower_program(main)
    print(output, flush=True)
    ir_color = sys.stderr.isatty() and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"
    for instance in lowered:
        listing = format_ir(instance.declaration, instance.sized_instructions,
                            color=ir_color, function_id=instance.function_id,
                            type_arguments=instance.type_arguments)
        print("\n" + listing, file=sys.stderr)



    linked_program = link(lowered)
    main_id = lowered[0].function_id
    main_start = linked_program.function_starts[main_id]


    vm = Vm(linked_program.instructions, main_start,
            stack=[0] * linked_program.frame_sizes_by_start[main_start],
            builtins=linked_program.builtins, frame_sizes_by_start=linked_program.frame_sizes_by_start)
    vm.run(trace=False)
    print(f"{vm.heap=}")

    

except SourceError as error:
    report(error)
    raise SystemExit(1) from None
