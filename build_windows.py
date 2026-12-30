"""Build a clean Windows onedir distribution. Never overwrite a deployed workspace."""
import argparse
import hashlib
from importlib import metadata
from pathlib import Path
import shutil
import struct
import sys

import PyInstaller.__main__

from statdesk import VERSION

ROOT = Path(__file__).resolve().parent
GGUF = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
GGUF_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"


def write_icon(path):
    """The native application mark, in Windows BGRA icon format."""
    data = bytearray()
    size = 96
    bars = [(10,24,30),(17,17,35),(24,10,38),(31,13,31),(38,18,24)]
    for j in reversed(range(size)):
        for i in range(size):
            x, y = (i+.5)/2,(j+.5)/2
            inside = max(0,abs(x-24)-9)**2+max(0,abs(y-24)-9)**2<=196
            stroke = any((x-a)**2+max(0,b-y,y-c)**2<2.9 for a,b,c in bars)
            dot = (x-10)**2+(y-17)**2<=4
            data.extend((255,255,255,255) if stroke else (196,225,102,255) if dot else (103,121,5,255 if inside else 0))
    header = struct.pack("<IIIHHIIIIII",40,size,size*2,1,32,0,len(data),0,0,0,0)
    dib = header + data + bytes(size*size//8)
    path.write_bytes(struct.pack("<HHHBBBBHHII",0,1,1,size,size,0,0,1,32,len(dib),22)+dib)


def copy_licenses(dest):
    out=dest/"licenses"
    shutil.copytree(ROOT/"licenses",out)
    shutil.copyfile(Path(sys.base_prefix)/"LICENSE.txt",out/"CPython-LICENSE.txt")
    packages=[]
    for dist in metadata.distributions():
        name=dist.metadata["Name"]
        if not name:
            continue
        files=[f for f in dist.files or [] if ".dist-info" in str(f) and
               f.name.lower().startswith(("license","copying","notice","copyright"))]
        folder=out/name
        for i,f in enumerate(files):
            folder.mkdir(exist_ok=True)
            shutil.copyfile(dist.locate_file(f),folder/f"{i+1}_{f.name}")
        packages.append(f"{name}=={dist.version}")
    (out/"python-build-environment.txt").write_text("\n".join(sorted(packages)),encoding="utf-8")


def copy_model(src,dest):
    weights=src/GGUF
    with weights.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=GGUF_SHA:
            raise ValueError("Unexpected Qwen weight SHA-256")
    out=dest/"local-model"
    (out/"llama").mkdir(parents=True)
    shutil.copyfile(weights,out/GGUF)
    for pattern in ("llama-server.exe","llama-server-impl.dll","llama-common.dll","llama.dll","mtmd.dll",
                    "ggml*.dll","libomp.dll","LICENSE*"):
        for source in (src/"llama").glob(pattern):
            shutil.copyfile(source,out/"llama"/source.name)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--distpath",type=Path,default=ROOT/"dist")
    parser.add_argument("--model",type=Path,help="A verified portable llama.cpp runtime and GGUF folder")
    args=parser.parse_args()
    target=args.distpath.resolve()/"StatDesk"
    if target.exists():
        raise SystemExit("输出目录已存在，请用 --distpath 指定新的构建位置，防止覆盖工作区。")
    build=ROOT/"build"
    build.mkdir(exist_ok=True)
    write_icon(build/"StatDesk.ico")
    options=["--name","StatDesk","--windowed","--onedir","--noupx","--log-level","WARN",
             "--distpath",str(target.parent),"--workpath",str(build/"work"),"--specpath",str(build),
             "--icon",str(build/"StatDesk.ico"),"--paths",str(ROOT),
             "--collect-submodules","uvicorn","--collect-data","docx","--collect-submodules","pyreadstat",
             "--collect-all","psycopg_binary",
             "--copy-metadata","opentelemetry-api","--copy-metadata","fastapi"]
    for name in ("pytest","striprtf","IPython","polars","scipy","pandas","matplotlib","tkinter","trustme"):
        options.extend(["--exclude-module",name])
    for name,dest in (("web","statdesk/web"),("sas","statdesk/sas"),("example.json","statdesk")):
        options.extend(["--add-data",str(ROOT/"statdesk"/name)+":"+dest])
    PyInstaller.__main__.run([*options,str(ROOT/"run.py")])
    shutil.copyfile(target/"StatDesk.exe",target/"StatDesk-Training.exe")
    copy_licenses(target)
    shutil.copytree(ROOT/"examples"/"HZN-204",target/"examples"/"HZN-204")
    for kind in ("pilot","intake"):
        (target/"examples"/kind).mkdir()
        for name in ("sample.csv","template.csv"):
            shutil.copyfile(ROOT/"examples"/kind/name,target/"examples"/kind/name)
    for name in ("challenge.csv","evaluation.csv"):
        shutil.copyfile(ROOT/"examples"/"intake"/name,target/"examples"/"intake"/name)
    if args.model:
        copy_model(args.model.resolve(),target)
    for name in ("README.md","VALIDATION.md","TEAM.md","ACCEPTANCE.md","ACCEPTANCE-2.1.md","UAT-2.1.csv"):
        if (ROOT/name).is_file():
            shutil.copyfile(ROOT/name,target/name)
    print("StatDesk",VERSION,target/"StatDesk.exe")


if __name__=="__main__":
    main()
