#!/bin/sh
set -eu
cd "$(dirname "$0")"
mcs -sdk:4.6 -target:library -warnaserror -out:Momodora.Memory.dll GameMemory.cs Sources107.cs
