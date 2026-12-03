#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
rev=1ac9b6cf37b90f2d5783dd7ef389bebbe1c68877
if [ ! -d upstream/.git ]; then
    git init upstream
    git -C upstream remote add origin https://github.com/autorunhq/autorun.git
fi
if ! git -C upstream cat-file -e "$rev^{commit}" 2>/dev/null; then
    git -C upstream fetch --progress --depth=1 origin "$rev"
fi
# The upstream directory is a disposable dependency cache, not the project.
# Never force checkout over an existing user worktree with a valid HEAD.
if ! git -C upstream rev-parse --verify HEAD >/dev/null 2>&1; then
    echo "Recovering incomplete initial upstream checkout"
    git -C upstream -c core.autocrlf=false checkout --progress --force --detach "$rev"
elif [ "$(git -C upstream rev-parse HEAD)" != "$rev" ]; then
    git -C upstream -c core.autocrlf=false checkout --progress --detach "$rev"
else
    echo "Pinned upstream revision already checked out"
fi
test -f upstream/dlls/ntdll/unix/horizon.c
test -f upstream/horizon-wine/source/pe_smoke.c
