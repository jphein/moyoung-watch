"""PUBLIC-repo guard: no LAN IPs, MACs, homelab hostnames or vault item names in tracked files.

Mechanism for the CLAUDE.md "PUBLIC repo" rule. Scans every `git ls-files` text file for:
  * RFC 1918 IPv4 addresses (10/8, 172.16/12, 192.168/16);
  * colon-separated MAC addresses, except the obvious placeholders in ALLOWED_MACS;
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
SELF = pathlib.Path(__file__).resolve()

PRIVATE_IP = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?!\.?\d)"
)
MAC = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])")
ALLOWED_MACS = {"AA:BB:CC:DD:EE:FF", "00:00:00:00:00:00", "06:05:04:03:02:01"}


def _tracked_text_files():
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                             check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    for rel in filter(None, out.decode().split("\0")):
        path = ROOT / rel
        if path == SELF or not path.is_file():  # SELF holds the positive-control samples
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary (face .bin, images)
        yield rel, data.decode("utf-8", "replace")


def _findings(check):
    hits = []
    for rel, text in _tracked_text_files():
        for n, line in enumerate(text.splitlines(), 1):
            for what in check(line):
                hits.append(f"{rel}:{n}: {what}")
    return hits


def test_scanner_sees_a_planted_leak():
    # positive control: the patterns must fire on real-looking values
    assert PRIVATE_IP.search("host 192.168.1.20 up")
    assert PRIVATE_IP.search("vm=10.0.0.5")
    assert PRIVATE_IP.search("the VM at 192.168.1.20.")  # sentence-final period
    assert not PRIVATE_IP.search("version 110.0.0.51")
    assert not PRIVATE_IP.search("oid 10.0.0.5.1")
    assert MAC.search("addr 12:34:56:78:9A:BC")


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
