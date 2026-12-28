# Anvil

Anvil is a small, statically typed language with a bytecode compiler and virtual machine. Run an `.anvil` file, inspect the bytecode, and follow each instruction as it changes the stack and heap.

## Try it

Paste this into a terminal from **any directory** on macOS or Linux. You don't need Python, Homebrew or a checkout.

```sh
( f=$(mktemp) || exit 1; trap 'rm -f "$f"' EXIT; curl -fsSL https://raw.githubusercontent.com/shmulisarmy/Anvil/master/dist/install-anvil.sh -o "$f" && sh "$f" )
```

Choose **fibonacci.anvil** from the 20 examples. You'll see the source followed by `5`. Try **fib-more.anvil** to run the same function on inputs 5 through 10.

[Inspect the installer](dist/install-anvil.sh) · [Browse the examples](examples)

## Watch Source to Bytecode

[![Watch the Fibonacci call tree grow as the VM executes the highlighted source line](docs/preview.jpg)](https://shmulisarmy.github.io/Anvil/)

[▶ Watch the full walkthrough · 6:29](https://shmulisarmy.github.io/Anvil/) · [Bytecode · 2:01](https://shmulisarmy.github.io/Anvil/#121) · [Fibonacci · 3:50](https://shmulisarmy.github.io/Anvil/#230) · [Heap allocation · 4:37](https://shmulisarmy.github.io/Anvil/#277)

## Run your own program

Run `anvil` from any folder to open the picker again. If your shell cannot find it, use `~/.local/bin/anvil`.

Copy an example to your current directory, edit it, and run it.

```sh
cp ~/.local/share/anvil/app/examples/fibonacci.anvil ./my-first.anvil
~/.local/bin/anvil my-first.anvil
~/.local/bin/anvil --ir my-first.anvil
~/.local/bin/anvil --debug my-first.anvil
```

`--ir` shows specialized instructions. `--debug` adds the VM trace and memory state. Program output goes to stdout. The compiler writes source listings and diagnostics to stderr.

## Installation details

The first install downloads a private [CPython runtime](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) and verifies its SHA-256 digest. Supported targets are Apple Silicon and Intel Macs, and glibc Linux on ARM64 and x86-64. The installer uses curl, tar, base64 and either shasum or sha256sum. The picker uses fzf if available and a numbered menu otherwise.

Reinstalling replaces the bundled files under `~/.local/share/anvil`. Save your own programs elsewhere. To uninstall, remove the `~/.local/bin/anvil` symlink and `~/.local/share/anvil` directory.

## From source

Run `sh install.sh` from the repository root or use Python 3.14 directly.

```sh
python3.14 -B main.py examples/fibonacci.anvil
python3.14 -B -m unittest discover -s tests -p test_main.py
```

See the [project map](AGENTS.md) and [packaging instructions](packaging/AGENTS.md) for the compiler modules, tests and installer build.
