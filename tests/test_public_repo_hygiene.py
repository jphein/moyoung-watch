"""PUBLIC-repo guard: no LAN IPs, MACs, homelab hostnames or vault item names in tracked files.

Mechanism for the CLAUDE.md "PUBLIC repo" rule. Scans every `git ls-files` file (binaries as
latin-1) for:
  * RFC 1918 IPv4 addresses (10/8, 172.16/12, 192.168/16);
  * MAC addresses in colon, hyphen or Cisco-dotted form, except the placeholders in ALLOWED_MACS;
  * any term listed in the gitignored `.public-denylist` (one per line, case-insensitive;
    `#` comments). Hostnames and vault item names live only there, since listing them here
    would leak them. Without that file the term check is skipped, not passed.
"""
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DENYLIST = ROOT / ".public-denylist"

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
# Boundaries: no digit or "digit." before, no digit or ".digit" after, so sentence punctuation and
# ellipses still match but longer dotted numbers (versions, OIDs) do not.
PRIVATE_IP = re.compile(
    r"(?<!\d)(?<!\d\.)(?:10\." + _OCTET + r"|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
    r"\." + _OCTET + r"\." + _OCTET + r"(?!\.?\d)"
)
_HEX = "[0-9A-Fa-f]"
# Colon, hyphen and Cisco-dotted forms. Bare 12-hex is not checked: BLE UUID tails and protocol
# constants in this repo match it. A hex byte dump longer than six groups may false-positive;
# that costs a test failure, never a missed leak.
MAC = re.compile(
    rf"(?<!{_HEX})(?:(?:{_HEX}{{2}}:){{5}}|(?:{_HEX}{{2}}-){{5}}){_HEX}{{2}}(?!{_HEX})"
    rf"|(?<!{_HEX})(?:{_HEX}{{4}}\.){{2}}{_HEX}{{4}}(?!{_HEX})"
)
ALLOWED_MACS = {"AA:BB:CC:DD:EE:FF", "00:00:00:00:00:00", "06:05:04:03:02:01"}


def _tracked_text_files():
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                             check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    for rel in filter(None, out.decode().split("\0")):
        path = ROOT / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        # Binary files (face .bin, images) are scanned too, byte-for-byte as latin-1, so an ASCII
        # address embedded in one is still seen. UTF-16 text is not decoded.
        binary = b"\0" in data[:8192]
        yield rel, data.decode("latin-1" if binary else "utf-8", "replace")


def _findings(check):
    hits = []
    for rel, text in _tracked_text_files():
        for n, line in enumerate(text.splitlines(), 1):
            for what in check(line):
                hits.append(f"{rel}:{n}: {what}")
    return hits


def test_scanner_sees_a_planted_leak():
    # Positive control. Samples are assembled at runtime so this file holds no literal address
    # and needs no exemption from its own scan.
    ip = ".".join(["192", "168", "1", "20"])
    ten = ".".join(["10", "0", "0", "5"])
    mac = ":".join(["12", "34", "56", "78", "9A", "BC"])
    for hit in (f"host {ip} up", f"vm={ten}", f"the VM at {ip}.", f"host...{ip}"):
        assert PRIVATE_IP.search(hit), hit
    for miss in (f"version 1{ten}1", f"oid {ten}.1", "v " + ".".join(["10", "999", "999", "999"])):
        assert not PRIVATE_IP.search(miss), miss
    dash, cisco = mac.replace(":", "-"), ".".join(["1234", "5678", "9ABC"])
    for hit in (f"addr {mac}", f"MAC {mac}: disconnected", f"id:{mac}", f"{mac}:disconnected",
                f"if {dash} up", f"cisco {cisco}"):
        assert MAC.search(hit), hit
    for miss in (f"{mac}0", f"0{mac}", "uuid 0000fee7-0000-1000-8000-00805f9b34fb"):
        assert not MAC.search(miss), miss


def test_no_private_ips_in_tracked_files():
    assert _findings(lambda line: PRIVATE_IP.findall(line)) == []


def test_no_real_macs_in_tracked_files():
    def macs(line):
        return [m for m in MAC.findall(line) if m.upper() not in ALLOWED_MACS]
    assert _findings(macs) == []


def test_no_denylisted_terms_in_tracked_files():
    if not DENYLIST.is_file():
        pytest.skip(".public-denylist absent: hostname/vault-name check not run")
    terms = [t.strip().lower() for t in DENYLIST.read_text().splitlines()
             if t.strip() and not t.lstrip().startswith("#")]
    assert _findings(lambda line: [t for t in terms if t in line.lower()]) == []
