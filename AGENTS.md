# Anvil

## Purpose

Use Anvil for the project name and anvil for the executable. Compile .anvil programs to bytecode and run them on the bundled VM. The README is the entry point for people trying the language.

## Ownership

- Root owns the README, install.sh, main.anvil and compiler modules. The child index covers examples, tests, packaging, notes and video production.
- Start at main.py for CLI behavior and pipeline order. Follow parser.py and ast_nodes.py for syntax, pre_compile.py, compile.py and type_checker.py for semantic checks, generate_ir.py and lower_ir.py for instructions, linker.py for targets, and vm.py, heap.py and builtin_functions.py for execution. Inspect formatter.py and ir_formatter.py for display changes.

## Local Contracts

- Before editing, read this file and follow the Child DOX Index to every affected folder. Read each AGENTS.md along each path, including any unlisted local instructions. Parent rules remain binding. The nearest file owns local details.
- After every meaningful edit, review each affected folder's AGENTS.md and update it for changed behavior, structure, inputs, outputs, constraints or verification. Keep stable instructions concise. Implementation-only changes can leave accurate instructions intact.
- Give each new durable area an AGENTS.md and link it from its direct parent. Repair indexes after moves or removals. Before finishing, recheck the chain and report verification and any deliberately unchanged contracts.
- Keep generated caches, environments, node_modules and temporary renders out of the index. The three brag-output directories are historical video projects, separate from brag-live.

## Work Guidance

- Keep program stdout separate from source, IR, debug traces and diagnostics on stderr. Preserve user-relative file arguments.
- Follow [packaging](packaging/AGENTS.md) when changing the launcher, compiler distribution or README install instructions. Follow [docs](docs/AGENTS.md) when replacing the featured film. In a production checkout, also read brag-live/AGENTS.md and any local child instructions.

## Verification

Run Python 3.14 with -B from the root. Use python3.14 -B main.py examples/fibonacci.anvil for a smoke test and python3.14 -B -m unittest discover -s tests for the suite. Check failures against the working baseline before attributing them to a change.

## Child DOX Index

- [examples](examples/AGENTS.md) — picker programs and checker fixtures
- [tests](tests/AGENTS.md) — regression tests and discovery
- [packaging](packaging/AGENTS.md) — installer source, build and clean-home checks
- [dist](dist/AGENTS.md) — downloadable installer
- [docs](docs/AGENTS.md) — compiler design notes
- [vm-notebook](vm-notebook/AGENTS.md) — worked bytecode simulations
