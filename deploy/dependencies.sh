#!/bin/sh
set -eu
umask 022
mkdir -p .deps
file=.deps/waitress.whl
curl --fail --silent --show-error --max-time 60 --proto '=https' https://files.pythonhosted.org/packages/8d/57/a27182528c90ef38d82b636a11f606b0cbb0e17588ed205435f8affe3368/waitress-3.0.2-py3-none-any.whl -o "$file.tmp"
echo "c56d67fd6e87c2ee598b76abdd4e96cfad1f24cacdea5078d382b1f9d7b5ed2e  $file.tmp" | sha256sum -c -
mv "$file.tmp" "$file"
