"""Writes packaging/version_info.txt from traderassist.__version__ and checks the git tag matches.

Usage (CI):  python packaging/make_version_info.py [tag]
"""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = (root / "src" / "traderassist" / "__init__.py").read_text(encoding="utf-8")
version = re.search(r'__version__ = "([^"]+)"', src).group(1)

if len(sys.argv) > 1:
    tag = sys.argv[1].lstrip("vV")
    if tag != version:
        sys.exit(f"Tag v{tag} does not match __version__ {version}; update src/traderassist/__init__.py")

nums = [int(x) for x in re.findall(r"\d+", version)[:3]] + [0]
while len(nums) < 4:
    nums.append(0)
t = tuple(nums[:4])
vi = (root / "packaging" / "version_info.txt").read_text(encoding="utf-8")
vi = re.sub(r"filevers=\([^)]*\)", f"filevers={t}", vi)
vi = re.sub(r"prodvers=\([^)]*\)", f"prodvers={t}", vi)
vi = re.sub(r"'FileVersion', '[^']*'", f"'FileVersion', '{version}'", vi)
vi = re.sub(r"'ProductVersion', '[^']*'", f"'ProductVersion', '{version}'", vi)
(root / "packaging" / "version_info.txt").write_text(vi, encoding="utf-8")
print(version)
