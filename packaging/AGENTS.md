# packaging

## Purpose

Build a single-file installer that works from any directory.

## Ownership

build.sh embeds compiler sources and .anvil examples into the installer. test.sh exercises a temporary HOME. The shared installation logic lives in ../install.sh.

## Local Contracts

Keep the CLI independent of system Python and preserve the caller’s directory and terminal input. Verify pinned platform digests before unpacking. Keep unrelated commands and directories intact.

## Work Guidance

Build from the root with sh packaging/build.sh > dist/install-anvil.sh. Check the source list before sharing. Keep README paths aligned with the actual artifact.

## Verification

Run sh packaging/test.sh and test the README command from outside the checkout in a terminal. Begin without ~/.local/bin on PATH. Verify that the README command makes bare anvil available in the same shell without editing startup files. Confirm picker selection, a path with spaces and reinstall without curl.

## Child DOX Index
