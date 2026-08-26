"""Offline regression tests for secret-safe GLM-OCR deployment logging.

Run from this directory with no Modal account, network, or GPU:

    python3 test_deployment_logging.py
"""

from __future__ import annotations

import shlex
import subprocess
import unittest
from pathlib import Path

from deployment_logging import REDACTED, format_command, redact_command


class DeploymentLoggingTests(unittest.TestCase):
    def test_separate_api_key_value_is_redacted(self):
        secret = "48-character-production-token-must-not-be-logged"
        command = ["vllm", "serve", "model", "--api-key", secret, "--port", 8100]

        rendered = format_command(command)

        self.assertNotIn(secret, rendered)
        self.assertEqual(shlex.split(rendered), redact_command(command))

    def test_equals_style_api_key_value_is_redacted(self):
        secret = "another-production-token"

        rendered = format_command(["vllm", f"--api-key={secret}"])

        self.assertEqual(rendered, f"vllm '--api-key={REDACTED}'")
        self.assertNotIn(secret, rendered)

    def test_redaction_does_not_mutate_the_command_given_to_popen(self):
        secret = "popen-still-needs-the-real-token"
        command = ["vllm", "--api-key", secret]

        redacted = redact_command(command)

        self.assertEqual(command[-1], secret)
        self.assertEqual(redacted[-1], REDACTED)

    def test_process_errors_carry_only_the_redacted_command(self):
        secret = "exception-output-must-not-leak-this"

        error = subprocess.CalledProcessError(
            1, cmd=redact_command(["vllm", "--api-key", secret])
        )

        self.assertNotIn(secret, str(error))
        self.assertIn(REDACTED, str(error))

    def test_snapshot_wires_redaction_into_logs_and_process_errors(self):
        source = (Path(__file__).parent / "glm_ocr_snapshot.py").read_text()

        self.assertIn('print("launching:", format_command(cmd))', source)
        self.assertIn("cmd=redact_command(p.args)", source)
        self.assertNotIn('print("launching:", " ".join(cmd))', source)


if __name__ == "__main__":
    unittest.main()
