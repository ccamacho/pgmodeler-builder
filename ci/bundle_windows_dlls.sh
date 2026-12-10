#!/bin/bash
# Copy every MinGW DLL imported by the files in $1, following the imports of the
# copied DLLs too. Names change between MSYS2 releases (libxml2-2 -> libxml2-16,
# libssl-3 -> libssl-4), so they are read from the binaries and never hardcoded.
set -euo pipefail

dir=$1
copied=1

while [ "$copied" -eq 1 ]; do
  copied=0
  while IFS= read -r -d '' file; do
    for dll in $(objdump -p "$file" | awk '/DLL Name:/ {print $3}'); do
      if [ ! -f "$dir/$dll" ] && [ -f "/mingw64/bin/$dll" ]; then
        cp -v "/mingw64/bin/$dll" "$dir/"
        copied=1
      fi
    done
  done < <(find "$dir" -type f \( -iname '*.exe' -o -iname '*.dll' \) -print0)
done
