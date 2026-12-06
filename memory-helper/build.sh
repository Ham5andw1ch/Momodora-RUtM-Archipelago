#!/bin/sh
set -eu
cd "$(dirname "$0")"
mcs -sdk:4.6 -target:exe -warnaserror -resource:../VERSION,Momodora.Version \
    -out:Momodora.MemoryHost.exe MemoryHost.cs GameMemory.cs Sources107.cs
