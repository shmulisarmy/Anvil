# examples

## Purpose

Supply runnable programs for the CLI picker and film.

## Ownership

Top-level .anvil files ship as examples. The interfaces subfolder ships separately.

## Local Contracts

Keep picker programs executable with a zero-argument main. The source picker compiles recursively without running programs. Compilation alone does not guarantee VM support.

## Work Guidance

Check brag-live/examples.json and encore/fibonacci.py before changing filmed examples. Rebuild the distribution after changes.

## Verification

Run changed files through main.py and check stdout and any intentional heap state. Run sh packaging/test.sh from the root.

## Child DOX Index

- [interfaces](interfaces/AGENTS.md) — reference and error cases
