"""Checks the licenses of the Python packages installed here.

    python scripts/licenses.py            fail if one is not allowed
    python scripts/licenses.py --list     also print a table for THIRD_PARTY.md

Run it inside an image to check exactly what ships. Needs only the standard library.
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import Distribution, distributions
from pathlib import Path

# LGPL is allowed: those packages are used unmodified, as separate libraries.
BLOCKED = re.compile(
    r"\bA?GPL|Affero|(?<!Lesser )General Public License|SSPL|BUSL|Commons Clause", re.I
)
ALLOWED = re.compile(
    r"MIT|BSD|Apache|ISC|PSF|Python Software|MPL|Mozilla|LGPL|Lesser General|HPND|Zlib|Unlicense|CC0"
    r"|CNRI|NVIDIA Proprietary|NVIDIA-Proprietary|Public Domain",
    re.I,
)
GPL_FILES = re.compile(
    r"^lib(x264|x265|xvidcore|postproc|rubberband|vidstab|fdk|cholmod)\S*\.so|^roc(gdb|gcore|coremerge)"
)
# Packages that do not state their license in a readable way, checked by hand.
CHECKED = {
    "cuda-toolkit": "NVIDIA Proprietary Software",  # an empty package that names others
    "faster-coco-eval": "Apache-2.0",
    "setuptools": "MIT",
    "torch-hungarian": "Apache-2.0",
}
# AMD states no license in its packages. They hold its own libraries and LLVM under these, and
# system libraries under the LGPL. worker/amd.sh removes the parts under the GPL.
AMD = re.compile(r"^rocm$|^rocm-sdk-(core|libraries|device-gfx\w+)$")
AMD_LICENSES = "MIT, NCSA, BSD, Apache-2.0, LGPL"


def license_of(package: Distribution) -> str:
    meta = package.metadata
    if AMD.search(meta["Name"].lower()):
        return AMD_LICENSES
    if expression := meta.get("License-Expression"):
        return expression
    classifiers = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::") and not c.endswith("OSI Approved")
    ]
    if classifiers:
        return "; ".join(classifiers)
    first = (meta.get("License") or "").strip().split("\n")[0]
    return first[:80]


def bundled(package: Distribution) -> list[str]:
    """GPL files inside a package, whatever license the package itself states."""
    found = [f for f in package.files or [] if GPL_FILES.search(f.name)]
    return [f.name for f in found if Path(str(f.locate())).exists()]


def main() -> None:
    rows, problems = [], []
    for package in distributions():
        name = package.metadata["Name"]
        text = CHECKED.get(name.lower()) or license_of(package)
        rows.append((name, package.version, text))
        # "MIT OR GPL-3.0" lets us choose, so one good option is enough.
        options = re.split(r"\bOR\b", text)
        if not any(ALLOWED.search(o) and not BLOCKED.search(o) for o in options):
            problems.append(f"{name} {package.version}: {text or 'no license stated'}")
        problems += [f"{name} {package.version} contains {file}" for file in bundled(package)]
    if "--list" in sys.argv:
        print("| Package | Version | License |\n|---|---|---|")
        for row in sorted(set(rows), key=lambda r: r[0].lower()):
            print("| " + " | ".join(row) + " |")
    if problems:
        sys.exit(
            "These licenses are not allowed or not known:\n  " + "\n  ".join(sorted(set(problems)))
        )
    print(f"{len(rows)} packages, all with an allowed license", file=sys.stderr)


if __name__ == "__main__":
    main()
