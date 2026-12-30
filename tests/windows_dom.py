"""Optional DOM integration test against a temporary packaged training workspace."""
import os
from pathlib import Path
import subprocess

from statdesk import VERSION
from windows_upgrade import edition


def test_packaged_ui_in_simulated_dom(tmp_path):
    exe=Path(os.environ["STATDESK_TEST_EXECUTABLE"]).resolve().with_name("StatDesk-Training.exe")
    script=Path(__file__).with_suffix(".mjs")
    with edition(exe,tmp_path/"demo",VERSION) as client:
        assert client.get("/api/health").json()["training"]
        client.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
        probe=subprocess.run(["node",str(script),str(exe.parent/"_internal"/"statdesk"/"web"),
                              str(client.base_url).rstrip("/")],creationflags=subprocess.CREATE_NO_WINDOW,
                             capture_output=True,encoding="utf-8",timeout=300)
        print(probe.stdout)
        assert probe.returncode==0,probe.stderr
