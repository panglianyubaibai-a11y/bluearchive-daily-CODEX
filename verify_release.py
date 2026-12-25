"""Check all V5 release files offline, without executing or extracting the archive."""
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SKILL = ROOT / "bluearchive-daily"
MD = "BlueArchive-Codex-V5.md"
ZIP = "bluearchive-daily-v5.zip"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def verify():
    index = {}
    for line in (DIST / "SHA256SUMS.txt").read_text("utf-8-sig").splitlines():
        checksum, name = line.split()
        require(name in {MD, ZIP} and name not in index, "Unknown or repeated artifact")
        index[name] = checksum.lower()
    require(set(index) == {MD, ZIP}, "Missing artifact")
    for name, checksum in index.items():
        require(sha256((DIST / name).read_bytes()).hexdigest() == checksum, name + " checksum mismatch")
    body = (DIST / MD).read_text("utf-8-sig")
    pattern = r"^<!-- BA-FILE ([A-Za-z0-9_./-]+) ([0-9a-f]{64}) -->\n~~~~~\n(.*?)\n~~~~~\n<!-- BA-END -->$"
    parts = re.findall(pattern, body, re.M | re.S)
    source = {}
    for name, checksum, script in parts:
        p = SKILL / name
        require(p.resolve().is_relative_to(SKILL.resolve()) and not p.is_symlink(), "Unexpected path")
        content = script.encode("utf-8")
        require(name not in source and sha256(content).hexdigest() == checksum, name + " block mismatch")
        require(p.read_bytes() == content, name + " differs from source")
        source[name] = content
    require(len(source) == 44 and "SKILL.md" in source, "Expected the complete V5 manifest")
    with ZipFile(DIST / ZIP) as archive:
        expected = {SKILL.name + "/" + name for name in source}
        require(len(archive.namelist()) == len(source) and set(archive.namelist()) == expected, "ZIP manifest mismatch")
        for name, content in source.items():
            require(archive.read(SKILL.name + "/" + name) == content, name + " differs from ZIP")
    print("V5 OK: 2 SHA-256 checksums and 44 identical files in source, Markdown and ZIP.")


if __name__ == "__main__":
    verify()
