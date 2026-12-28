# Generic IR

Use the project environment for LLVM tests.

```sh
uv venv .venv
uv pip install -r requirements.txt
.venv/bin/python -B -m unittest
```

The frontend still ends at type checking. The examples in `tests/test_generic_ir.py`
construct IR directly. To describe a checked `generic_add[T]` body, use the
actual parameter symbol from the checker.

```python
import generic_ir as g
from compiler_tools import resolve_type_reference

decl = program.get_declaration("generic_add")
t = resolve_type_reference(decl, decl.parameters[0].type)
a, b, total = (g.Value(name, t) for name in ("a", "b", "total"))
add = g.Binary(total, "+", a, b)
entry = g.Block("entry", (add,), g.Return(total))
template = g.Function(decl.name, (a, b), t, (entry,), (t,))

from ast_nodes import INT, STRING
integer_add = g.specialize(template, (INT,))
string_add = g.specialize(template, (STRING,))
```

Specialization substitutes types. It assumes the frontend has checked constraints.
It preserves the operation so the emitter can select integer arithmetic, string
concatenation, or an overloaded method. A nested call carries concrete type
arguments after specialization. Compiling the callee is a separate step.

Reuse the same Value object at every use of a definition. Names are for display.
Use a pointer Value directly for address-of, Load for reads and Store for writes.
FieldAddress takes a declaration index. LLVM computes the byte offset from the
specialized layout. ExtractField reads a temporary aggregate directly.

A block ends in Jump, Branch or Return. Use branches for loops, conditionals and
short-circuit evaluation. Phi merges values from predecessor blocks. The LLVM
example in test_llvm_field_access maps Values to llvmlite objects per function.
