"""Run after windows_examples.py to exercise the packaged browser verifier on its files."""
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile


def test_packaged_handoff_checks_with_training_packets():
    source=Path(os.environ["STATDESK_EXAMPLES_DIR"])
    app=Path(os.environ["STATDESK_TEST_EXECUTABLE"]).resolve().parent
    checks={name:digest for digest,name in (line.split("  ",1) for line in
            (source/"SHA256.txt").read_text(encoding="utf-8").splitlines())}
    packets=[]
    for department,code in (("DM","QC-01"),("MW","T14.2.1"),("PV","T14.3.1")):
        name=f"{department}-{code}.zip"
        data=(source/name).read_bytes()
        assert checks[name]==sha256(data).hexdigest()
        files={"packet.zip":b64encode(data).decode()}
        with ZipFile(source/name) as archive:
            manifest=json.loads(archive.read("manifest.json"))
            assert manifest["training"] and manifest["department"]==department.lower()
            for component in manifest["files"]:
                files[component]=b64encode(archive.read(component)).decode()
        packets.append(dict(department=department,files=files,manifest=manifest,sha=checks[name]))
    subprocess.run(["node",str(Path(__file__).with_suffix(".mjs")),str(app)],
                   input=json.dumps(packets).encode(),check=True)
