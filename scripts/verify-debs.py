"""Verify .deb files against Ubuntu's signed apt metadata.

Usage: python3 -I verify-debs.py DEB_DIR
Chain: archive keyring -> InRelease signature -> Packages hash -> .deb hash.
"""
import hashlib, pathlib, subprocess, sys, tempfile

KEYRING = "/usr/share/keyrings/ubuntu-archive-keyring.gpg"
LISTS = pathlib.Path("/var/lib/apt/lists")


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


trusted = {}
for inrelease in sorted(LISTS.glob("*.ubuntu.com_ubuntu_dists_*_InRelease")):
    with tempfile.TemporaryDirectory() as d:
        out = pathlib.Path(d) / "Release"
        # --output yields only the text the signature covers.
        subprocess.run(["gpgv", "--keyring", KEYRING, "--output", out, inrelease],
                       check=True, capture_output=True)
        release = out.read_text()
    signed, in_sha = {}, False
    for line in release.splitlines():
        if not line.startswith(" "):
            in_sha = line == "SHA256:"
        elif in_sha:
            digest, _, name = line.split()
            signed[name] = digest
    prefix = inrelease.name.removesuffix("InRelease")
    for packages in sorted(LISTS.glob(prefix + "*_binary-amd64_Packages")):
        component = packages.name.removeprefix(prefix).split("_")[0]
        if sha256(packages) != signed.get(f"{component}/binary-amd64/Packages"):
            sys.exit(f"FAIL index does not match signed Release: {packages.name}")
        for stanza in packages.read_text().split("\n\n"):
            f = dict(l.split(": ", 1) for l in stanza.splitlines() if ": " in l and l[0] != " ")
            if "SHA256" in f:
                trusted[f["SHA256"]] = (f["Package"], f["Version"], prefix.split("dists_")[1].strip("_"))
    print(f"signature ok: {inrelease.name}")

debs = sorted(pathlib.Path(sys.argv[1]).glob("*.deb"))
bad = 0
for deb in debs:
    hit = trusted.get(sha256(deb))
    print("ok  " if hit else "FAIL", *(hit or (deb.name,)))
    bad += not hit
print(f"{len(debs) - bad} of {len(debs)} verified")
sys.exit(1 if bad or not debs else 0)
