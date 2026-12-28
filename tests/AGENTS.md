# tests

## Purpose

Check compiler and VM behavior with unittest.

## Ownership

Match test modules to parser, checker, lowering, linker, heap, formatting and CLI changes.

## Local Contracts

Run discovery from the repository root so imports and example paths resolve. Use .anvil filenames for source fixtures and CLI arguments. Preserve positive and intentional diagnostic cases.

## Work Guidance

Use test_main.py for file paths, streams and selection. Packaging integration runs separately via packaging/test.sh.

## Verification

python3.14 -B -m unittest discover -s tests -p test_main.py runs just the CLI tests. Some older IR tests reference removed modules. Report discovery errors separately from assertion failures.

## Child DOX Index
