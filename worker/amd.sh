#!/bin/sh
# Adjusts AMD's packages. Run by the Dockerfile, in the same step that installs them, so that no
# layer of the image contains what is removed here.
set -eu
core=$(python -c "import sysconfig; print(sysconfig.get_path('purelib'))")/_rocm_sdk_core

# In WSL 2, AMD's runtime looks for two libraries without the number that their files end with.
# Without the first it finds no GPU. Without the second it waits forever. The second is not
# looked for in AMD's own folder.
test -e "$core/lib/librocdxg.so.1" && test -e "$core/lib/libhsa-runtime64.so.1"
ln -s librocdxg.so.1 "$core/lib/librocdxg.so"
ln -s "$core/lib/libhsa-runtime64.so.1" /usr/lib/libhsa-runtime64.so

# The debugger is GPL, and not used here.
rm -r "$core"/bin/rocgdb* "$core"/bin/rocgcore* "$core/bin/roccoremerge" "$core/share/rocgdb"

# So are parts of CHOLMOD. PyTorch does not start without it, but only solving large sparse
# equations uses it. So this has the same functions, which stop the program if they are ever used.
rm "$core"/lib/host-math/lib/libcholmod.so*
for name in allocate_dense allocate_sparse analyze analyze_ordering drop factorize finish \
    free_dense free_factor free_sparse solve start; do
    echo "void cholmod_$name(void) { __builtin_trap(); }"
done | "$core/lib/llvm/bin/clang" -x c - -shared -fPIC -nostdlib -fuse-ld=lld \
    -Wl,-soname,libcholmod.so.5 -o /usr/lib/libcholmod.so.5
