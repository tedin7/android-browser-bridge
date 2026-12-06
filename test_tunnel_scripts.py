"""Tests for Termux tunnel supervisor, Termux:Boot entrypoint, and systemd unit."""
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SUPERVISOR = ROOT / "scripts" / "termux-bridge-supervisor.sh"
BOOT_SCRIPT = ROOT / "scripts" / "termux-boot-bridge.sh"
SERVICE_UNIT = ROOT / "scripts" / "relay-tunnel.service"
ALWAYS_ON_DOC = ROOT / "docs" / "ALWAYS_ON.md"


class TunnelScriptsTest(unittest.TestCase):
    def test_bash_syntax(self):
        for script in (SUPERVISOR, BOOT_SCRIPT):
            result = subprocess.run(
                ["bash", "-n", str(script)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, f"bash -n failed for {script}: {result.stderr}")

    def test_supervisor_dry_run_and_check_with_remote_host(self):
        env = os.environ.copy()
        env["REMOTE_HOST"] = "agent.example"
        env.pop("LOCAL_BROKER_PORT", None)
        env.pop("REMOTE_AGENT_PORT", None)
        env.pop("REMOTE_UDS_PATH", None)
        for flag in ("--dry-run", "--check"):
            result = subprocess.run(
                ["bash", str(SUPERVISOR), flag],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            out = result.stdout
            self.assertIn("AUTOSSH_GATETIME=0", out)
            self.assertIn("AUTOSSH_POLL=10", out)
            self.assertIn("-M 0", out)
            self.assertIn("ExitOnForwardFailure=yes", out)
            self.assertIn("IdentitiesOnly=yes", out)
            self.assertIn("ControlMaster=no", out)
            self.assertIn("ControlPath=none", out)
            self.assertIn("ServerAliveInterval=3", out)
            self.assertIn("ServerAliveCountMax=2", out)
            self.assertIn("ConnectTimeout=5", out)
            self.assertIn("127.0.0.1:18767:127.0.0.1:8766", out)
            self.assertIn("agent.example", out)

    def test_supervisor_uds_dry_run(self):
        env = os.environ.copy()
        env["REMOTE_HOST"] = "agent.example"
        env["REMOTE_UDS_PATH"] = "/tmp/bridge-test.sock"
        result = subprocess.run(
            ["bash", str(SUPERVISOR), "--dry-run"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("-R /tmp/bridge-test.sock:127.0.0.1:8766", out)
        self.assertNotIn("127.0.0.1:18767:127.0.0.1:8766", out)

    def test_supervisor_empty_remote_host_fails_cleanly(self):
        env = os.environ.copy()
        env["REMOTE_HOST"] = ""
        result = subprocess.run(
            ["bash", str(SUPERVISOR), "--dry-run"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("REMOTE_HOST", result.stderr)

    def test_relay_tunnel_service_directives(self):
        text = SERVICE_UNIT.read_text(encoding="utf-8")
        self.assertIn("AUTOSSH_GATETIME=0", text)
        self.assertIn("AUTOSSH_POLL=10", text)
        self.assertIn("ExitOnForwardFailure=yes", text)
        self.assertIn("IdentitiesOnly=yes", text)
        self.assertIn("ControlMaster=no", text)
        self.assertIn("ControlPath=none", text)
        self.assertIn("ServerAliveInterval=3", text)
        self.assertIn("ServerAliveCountMax=2", text)
        self.assertIn("ConnectTimeout=5", text)
        self.assertIn("Restart=always", text)
        self.assertIn("RestartSec=2", text)
        self.assertIn("ClientAliveInterval 5", text)
        self.assertIn("ClientAliveCountMax 3", text)

    def test_boot_script_expected_hooks(self):
        text = BOOT_SCRIPT.read_text(encoding="utf-8")
        first_line = text.splitlines()[0]
        self.assertEqual(first_line, "#!/data/data/com.termux/files/usr/bin/bash")
        self.assertNotIn("env bash", first_line)
        self.assertIn("termux-wake-lock", text)
        self.assertIn("tunnel.env", text)
        self.assertIn("tmux -S", text)
        self.assertIn(".browser-bridge.sock", text)

    def test_always_on_doc_hardening_coverage(self):
        text = ALWAYS_ON_DOC.read_text(encoding="utf-8")
        for needle in (
            "StreamLocalBindUnlink",
            "UnusedConnectionTimeout none",
            "PerSourcePenalties",
            "use_freezer",
            "/healthz",
        ):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
