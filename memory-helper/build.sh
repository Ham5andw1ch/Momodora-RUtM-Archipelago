#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p out/MomodoraBridge
mcs -sdk:4.6 -target:exe -warnaserror -resource:../VERSION,Momodora.Version \
    -out:out/MomodoraBridge/Momodora.MemoryHost.exe MemoryHost.cs GameMemory.cs Sources107.cs
