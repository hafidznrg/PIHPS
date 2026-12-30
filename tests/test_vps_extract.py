"""Skrip VPS (ops/vps-extract) dengan uv, curl, dan crontab palsu: tanpa jaringan atau cron asli."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parent.parent / "ops" / "vps-extract"
pytestmark = pytest.mark.skipif(
    os.name == "nt" or not shutil.which("flock"), reason="skrip Linux, butuh flock"
)

UV = """#!/bin/bash
echo "uv $*" >> "$HOME/panggilan"
if [[ $* == *pihps.extract* ]]; then
  [[ -n $STUB_MANIFEST ]] && echo '{}' > extract_manifest.json
  exit "${STUB_CODE:-0}"
fi
if [[ $* == *"python -"* ]]; then cat > /dev/null; fi
exit 0
"""
CURL = """#!/bin/bash
cat > /dev/null
echo "curl $*" >> "$HOME/panggilan"
"""
CRONTAB = """#!/bin/bash
if [[ $1 == -l ]]; then cat "$HOME/crontab" 2>/dev/null; else cat > "$HOME/crontab"; fi
"""
ENV = "\n".join(
    f"{k}='rahasia-{k}'"
    for k in (
        "R2_ENDPOINT",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
        "R2_BUCKET",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    )
)


class Vps:
    """HOME sementara berisi clone dari origin lokal dan program palsu di depan PATH."""

    def __init__(self, root: Path) -> None:
        self.home, self.repo = root / "home", root / "home" / "pihps"
        origin, bin_ = root / "origin", root / "bin"
        shutil.copytree(OPS, origin / "ops" / "vps-extract")
        bin_.mkdir()
        self.home.mkdir()
        for name, body in {"uv": UV, "curl": CURL, "crontab": CRONTAB}.items():
            (bin_ / name).write_text(body)
            (bin_ / name).chmod(0o755)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(origin)]
        for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "awal"]):
            subprocess.run([*git, *args], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(self.repo)], check=True)
        self.env_file = self.home / ".config" / "pihps-extract.env"
        self.env_file.parent.mkdir()
        self.env_file.write_text(ENV)
        self.env_file.chmod(0o600)
        self.env = {"HOME": str(self.home), "PATH": f"{bin_}:/usr/bin:/bin", "TZ": "UTC"}

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        path = str(self.repo / "ops" / "vps-extract" / script)
        return subprocess.run(
            ["bash", path, *args], env=self.env | env, capture_output=True, text=True, timeout=30
        )

    def calls(self) -> str:
        path = self.home / "panggilan"
        return path.read_text() if path.exists() else ""


@pytest.fixture
def vps(tmp_path: Path) -> Vps:
    return Vps(tmp_path)


def test_run_defaults_to_31_days_and_passes_arguments(vps: Vps):
    assert vps.run("run.sh", STUB_MANIFEST="1").returncode == 0
    assert "pihps.extract --notify failure --days 31\n" in vps.calls()
    assert vps.run("run.sh", "--start", "2026-12-01", STUB_MANIFEST="1").returncode == 0
    assert "pihps.extract --notify failure --start 2026-12-01\n" in vps.calls()
    assert "curl" not in vps.calls()


def test_blocked_run_keeps_exit_code_without_second_alert(vps: Vps):
    res = vps.run("run.sh", STUB_MANIFEST="1", STUB_CODE="3")
    assert res.returncode == 3
    assert vps.calls().count("pihps.extract") == 1  # tidak diulang
    assert "curl" not in vps.calls()  # extractor sudah mengirim ringkasannya sendiri


def test_crash_before_manifest_alerts_without_leaking_token(vps: Vps):
    (vps.repo / "extract_manifest.json").write_text("{}")  # sisa run lama tidak boleh menutupi
    res = vps.run("run.sh", STUB_CODE="1")
    assert res.returncode == 1
    assert "sebelum pengambilan selesai (kode 1)" in vps.calls()
    assert "rahasia-TELEGRAM_BOT_TOKEN" not in vps.calls() + res.stdout + res.stderr


def test_missing_credentials_never_reach_bi(vps: Vps):
    vps.env_file.unlink()
    assert vps.run("run.sh").returncode == 1
    assert "pihps.extract" not in vps.calls()


@pytest.mark.parametrize(
    ("tz", "expected"), [("UTC", "23 8 * * 0 "), ("Asia/Jakarta", "23 15 * * 0 ")]
)
def test_setup_installs_one_cron_line_and_keeps_others(vps: Vps, tz: str, expected: str):
    other = "45 8 * * 1-5 bash jisdor # jisdor-vps (D-86)"
    (vps.home / "crontab").write_text(other + "\n")
    for _ in range(2):  # aman diulang
        res = vps.run("setup.sh", TZ=tz)
        assert res.returncode == 0, res.stderr
    lines = (vps.home / "crontab").read_text().splitlines()
    assert lines[0] == other and len(lines) == 2
    assert lines[1].startswith(expected) and lines[1].endswith("# pihps-extract")
    assert "pihps.extract" not in vps.calls()


def test_setup_rejects_readable_credentials(vps: Vps):
    vps.env_file.chmod(0o644)
    res = vps.run("setup.sh")
    assert res.returncode == 1 and "600" in res.stderr
    assert not (vps.home / "crontab").exists()
