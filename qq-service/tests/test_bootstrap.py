import json
import os
from pathlib import Path
import subprocess
import unittest


class BootstrapTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows PowerShell regression')
    def test_inspect_only_writes_valid_status_json(self):
        script = Path(__file__).resolve().parents[1] / 'start-services.ps1'
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script), '-InspectOnly'],
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        status = json.loads(result.stdout.decode('utf-8'))
        self.assertEqual(status['phase'], 'finished')
        self.assertIn('bridge_pid', status)
        self.assertIn('workbench_ready', status)
