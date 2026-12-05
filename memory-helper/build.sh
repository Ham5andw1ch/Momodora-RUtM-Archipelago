#!/bin/sh
set -eu
cd "$(dirname "$0")"
mcs -sdk:4.6 -target:library -warnaserror -out:Momodora.Memory.dll GameMemory.cs Sources107.cs
mcs -sdk:4.6 -target:exe -warnaserror -r:Momodora.Memory.dll -resource:../VERSION,Momodora.Version \
    -out:Momodora.MemoryHost.exe MemoryHost.cs
