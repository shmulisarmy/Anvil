# compiler1

A compiler and virtual machine for a small, statically typed language. Run a `.code` file, inspect the bytecode, and follow each instruction as it changes the stack and heap.

## Try it

Paste this into a terminal from **any directory** on macOS or Linux. You don't need Python, Homebrew or a checkout.

```sh
( f=$(mktemp) || exit 1; trap 'rm -f "$f"' EXIT; curl -fsSL https://raw.githubusercontent.com/shmulisarmy/compiler1/master/dist/install-compiler1.sh -o "$f" && sh "$f" )
```

Choose **fibonacci.code** from the 20 examples. You'll see the source followed by `5`. Try **fib-more.code** to run the same function on inputs 5 through 10.

[Inspect the installer](dist/install-compiler1.sh) · [Browse the examples](examples)

## Watch Source to Bytecode

[![Watch the Fibonacci call tree grow as the VM executes the highlighted source line](docs/preview.jpg)](https://shmulisarmy.github.io/compiler1/)

[▶ Watch the full walkthrough · 6:29](https://shmulisarmy.github.io/compiler1/) · [Bytecode · 2:01](https://shmulisarmy.github.io/compiler1/#121) · [Fibonacci · 3:50](https://shmulisarmy.github.io/compiler1/#230) · [Heap allocation · 4:37](https://shmulisarmy.github.io/compiler1/#277)

## Run your own program

Open the picker again with `~/.local/bin/compiler1`. If `~/.local/bin` is on your PATH, use `compiler1` anywhere.

Copy an example to your current directory, edit it, and run it.

```sh
cp ~/.local/share/compiler1/app/examples/fibonacci.code ./my-first.code
~/.local/bin/compiler1 my-first.code
~/.local/bin/compiler1 --ir my-first.code
~/.local/bin/compiler1 --debug my-first.code
```

`--ir` shows specialized instructions. `--debug` adds the VM trace and memory state. Program output goes to stdout. The compiler writes source listings and diagnostics to stderr.

## Installation details

The first install downloads a private [CPython runtime](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) and verifies its SHA-256 digest. Supported targets are Apple Silicon and Intel Macs, and glibc Linux on ARM64 and x86-64. The installer uses curl, tar, base64 and either shasum or sha256sum. The picker uses fzf if available and a numbered menu otherwise.

Reinstalling replaces the bundled files under `~/.local/share/compiler1`. Save your own programs elsewhere. To uninstall, remove the `~/.local/bin/compiler1` symlink and `~/.local/share/compiler1` directory.

## From source

Run `sh install.sh` from the repository root or use Python 3.14 directly.

```sh
python3.14 -B main.py examples/fibonacci.code
python3.14 -B -m unittest discover -s tests -p test_main.py
```

See the [project map](AGENTS.md) and [packaging instructions](packaging/AGENTS.md) for the compiler modules, tests and installer build.
