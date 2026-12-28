#!/bin/sh
set -eu

# packaging/build.sh embeds this same source tree for single-file distribution.
unpack_compiler() {
    src=$(CDPATH='' cd "$(dirname "$0")" && pwd)
    cp "$src"/*.py "$1/"
    cp -R "$src/examples" "$1/"
}

root="$HOME/.local/share/compiler1"
bin="$HOME/.local/bin"
command="$bin/compiler1"
mkdir -p "$root" "$bin"
if [ -e "$command" ] || [ -L "$command" ]; then
    if [ "$(readlink "$command" || true)" != "$root/app/compiler1" ]; then
        echo "Refusing to replace an unrelated file at $command" >&2
        exit 1
    fi
fi

if [ -e "$root/app" ] && [ ! -f "$root/app/.compiler1-install" ]; then
    echo "Refusing to replace an unrelated directory at $root/app" >&2
    exit 1
fi

stage=$(mktemp -d "$root/install.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
mkdir "$stage/app"
unpack_compiler "$stage/app"
# These checker fixtures use unsupported string instructions or intentionally fail.
mkdir "$stage/app/reference"
mv "$stage/app/examples/interfaces" "$stage/app/reference/"
touch "$stage/app/.compiler1-install"

# SHA-256 digests from astral-sh/python-build-standalone release 20261215.
case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)
        target=aarch64-apple-darwin
        digest=31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c ;;
    Darwin-x86_64)
        target=x86_64-apple-darwin
        digest=9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191 ;;
    Linux-aarch64|Linux-arm64)
        target=aarch64-unknown-linux-gnu
        digest=0d5e1d3b73331d78d11d2d8653f20fb6efb1ac2fac62845cd7fdd87dc2da2758 ;;
    Linux-x86_64)
        target=x86_64-unknown-linux-gnu
        digest=af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19 ;;
    *) echo "Requires macOS or glibc Linux on ARM64 or x86-64." >&2; exit 1 ;;
esac

runtime="cpython-3.14.11+20261215-$target"
if [ ! -x "$root/$runtime/bin/python3" ]; then
    echo "Downloading the private Python runtime for $target..."
    url="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$runtime-install_only_stripped.tar.gz"
    curl -fLsS --retry 2 "$url" -o "$stage/python.tar.gz"
    (
        cd "$stage"
        if command -v sha256sum >/dev/null; then
            echo "$digest  python.tar.gz" | sha256sum -c -
        else
            echo "$digest  python.tar.gz" | shasum -a 256 -c -
        fi
        tar -xzf python.tar.gz
        mv python "$root/$runtime"
    )
fi

ln -s "$root/$runtime/bin/python3" "$stage/app/python"
cat > "$stage/app/compiler1" <<'LAUNCH'
#!/bin/sh
app="$HOME/.local/share/compiler1/app"
exec "$app/python" -E -s -S -B "$app/main.py" "$@"
LAUNCH
chmod +x "$stage/app/compiler1"
app="$stage/app"
if ! "$app/python" -E -s -S -B "$app/main.py" "$app/examples/fibonacci.code" > "$stage/result" 2> "$stage/log"; then
    cat "$stage/log" >&2
    exit 1
fi

if [ -d "$root/app" ]; then
    mv "$root/app" "$stage/previous"
fi
if ! mv "$stage/app" "$root/app"; then
    if [ -d "$stage/previous" ]; then mv "$stage/previous" "$root/app"; fi
    exit 1
fi
if [ ! -L "$command" ]; then ln -s "$root/app/compiler1" "$command"; fi
echo "Installed $command"
case ":$PATH:" in
    *":$bin:"*) echo "Run again with compiler1" ;;
    *) echo 'Run again with ~/.local/bin/compiler1' ;;
esac
echo "Examples: $root/app/examples"
if [ -t 0 ] && [ -t 2 ]; then
    "$command"
fi
