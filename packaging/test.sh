#!/bin/sh
# Test the actual distribution without access to system Python, uv, brew or fzf.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sh packaging/build.sh > "$tmp/install.sh"
mkdir "$tmp/bin"
for tool in sh base64 cat chmod curl ln mkdir mktemp mv readlink rm tar touch uname; do
    ln -s "$(command -v "$tool")" "$tmp/bin/$tool"
done
if command -v sha256sum >/dev/null; then
    ln -s "$(command -v sha256sum)" "$tmp/bin/sha256sum"
else
    ln -s "$(command -v shasum)" "$tmp/bin/shasum"
fi
export HOME="$tmp/new home" PATH="$tmp/bin"
cd "$tmp"
sh install.sh </dev/null
rm bin/curl
sh install.sh </dev/null
runner="$HOME/.local/bin/compiler1"
examples="$HOME/.local/share/compiler1/app/examples"
test -f "$examples/../reference/interfaces/invalid_wrapper.code"
for file in "$examples"/*.code; do
    "$runner" "$file" </dev/null >/dev/null 2>log || { cat log; exit 1; }
done
cat "$examples/fibonacci.code" > "my file.code"
test "$("$runner" --ir "my file.code" 2>log)" = 5
echo "Installer checks passed"
