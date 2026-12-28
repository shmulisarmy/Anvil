#!/bin/sh
# Write a self-contained compiler installer to stdout. Only the runtime is fetched.
set -eu
cd "$(dirname "$0")/.."
archive=$(mktemp)
trap 'rm -f "$archive" "$archive.b64"' EXIT
COPYFILE_DISABLE=1 tar -czf "$archive" ./*.py examples/*.anvil examples/interfaces/*.anvil
cat <<'HEADER'
#!/bin/sh
set -eu
unpack_compiler() {
    base64 -d > "$stage/compiler.tar.gz" <<'PAYLOAD'
HEADER
base64 < "$archive" > "$archive.b64"
fold -w 76 < "$archive.b64"
echo
cat <<'FOOTER'
PAYLOAD
    tar -xzf "$stage/compiler.tar.gz" -C "$1"
}
FOOTER
sed -n '/^root=/,$p' install.sh
