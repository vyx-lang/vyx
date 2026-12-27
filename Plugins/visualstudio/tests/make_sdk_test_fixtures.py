from pathlib import Path
import argparse, tarfile, io, struct
parser=argparse.ArgumentParser();parser.add_argument("output",type=Path);a=parser.parse_args()
a.output.mkdir(parents=True,exist_ok=False)
def build(name,items):
    with tarfile.open(a.output/(name+".tar.gz"),"w:gz",format=tarfile.USTAR_FORMAT) as t:
        for pathname,kind in items:
            meta=tarfile.TarInfo(pathname)
            if kind=="file":
                data=b"bad";meta.size=len(data);t.addfile(meta,io.BytesIO(data))
            elif kind=="link":
                meta.type=tarfile.SYMTYPE;meta.linkname="../outside";t.addfile(meta)
            elif kind=="hard":
                meta.type=tarfile.LNKTYPE;meta.linkname="../outside";t.addfile(meta)
            elif kind=="fifo":
                meta.type=tarfile.FIFOTYPE;t.addfile(meta)
build("traversal",[("../escape","file")])
build("absolute",[("/outside","file")])
build("drive",[("C:/path/file","file")])
build("backslash",[("a\\\\b","file")])
build("duplicate",[("a","file"),("a","file")])
build("case",[("File","file"),("file","file")])
build("parent-alias",[("Directory/x","file"),("directory/y","file")])
build("unicode-alias",[("caf\u00e9/x","file"),("cafe\u0301/y","file")])
build("reserved",[("AUX.txt","file")])
build("ads",[("file:stream","file")])
build("symlink",[("link","link")])
build("hardlink",[("link","hard")])
build("fifo",[("pipe","fifo")])
b=bytearray(128);b[:2]=b"MZ";struct.pack_into("<I",b,0x3c,64);struct.pack_into("<IH",b,64,0x00004550,0xaa64)
(a.output/"arm64.exe").write_bytes(b)
print("created",len(list(a.output.iterdir())),"isolated malicious archive/PE fixtures")
