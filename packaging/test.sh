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
runner="$HOME/.local/bin/anvil"
examples="$HOME/.local/share/anvil/app/examples"
test -f "$examples/../reference/interfaces/invalid_wrapper.anvil"
for file in "$examples"/*.anvil; do
    "$runner" "$file" </dev/null >/dev/null 2>log || { cat log; exit 1; }
done
cat "$examples/fibonacci.anvil" > "my file.anvil"
test "$("$runner" --ir "my file.anvil" 2>log)" = 5
echo "Installer checks passed"
