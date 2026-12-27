"""Native storage ABI integration test; production LSP uses real Vyx AST rows.
Optional --pairs is a storage-only synthetic benchmark, not an LSP claim.
"""
import argparse, ctypes as C, os, pathlib, struct, subprocess, sys, tempfile, time, multiprocessing as mp

U32=struct.Struct("<I")
U64=C.c_uint64; I32=C.c_int32; PTR=C.c_void_p; P_I32=C.POINTER(I32); P_U64=C.POINTER(U64)

def packed(items): return b"".join(U32.pack(len(s))+s for s in items)
def row(name,kind,line=0,col=0,endline=None,endcol=None):
    if isinstance(name,str):name=name.encode()
    if endline is None:endline=line
    if endcol is None:endcol=col+len(name)
    return packed([name])+struct.pack("<5I",kind,line,col,endline,endcol)

def strings(data):
    n=U32.unpack_from(data)[0];at=4;out=[]
    for _ in range(n):
        sz=U32.unpack_from(data,at)[0];at+=4;out.append(data[at:at+sz].decode());at+=sz
    assert at==len(data);return out

def result_rows(data):
    n=U32.unpack_from(data)[0];at=4;out=[]
    for _ in range(n):
        vals=[]
        for _ in range(3):
            sz=U32.unpack_from(data,at)[0];at+=4;vals.append(data[at:at+sz].decode());at+=sz
        vals.extend(struct.unpack_from("<5I",data,at));at+=20;out.append(tuple(vals))
    assert at==len(data);return out

class API:
    def __init__(self,lib):
        self.d=C.CDLL(str(lib))
        def fn(name,restype,*args):
            f=getattr(self.d,"rt_lsp_catalog_"+name);f.restype=restype;f.argtypes=args;setattr(self,name,f)
        fn("fingerprint",U64,PTR,I32);fn("cache_path",PTR,PTR,I32,PTR,I32,P_I32)
        fn("open",PTR,PTR,I32);fn("close",None,PTR);fn("free",None,PTR)
        fn("status",I32,PTR);fn("dirty",I32,PTR);fn("begin",I32,PTR);fn("finish",I32,PTR)
        fn("touch",I32,PTR,PTR,I32,U64);fn("replace",I32,PTR,PTR,I32,U64,PTR,I32,PTR,I32,PTR,I32)
        fn("save",I32,PTR,PTR,I32);fn("count",U64,PTR);fn("files",I32,PTR);fn("kind_count",U64,PTR,I32)
        fn("counts",I32,PTR,P_U64,P_U64,P_U64);fn("sources",PTR,PTR,PTR,I32,P_I32)
        fn("imports",PTR,PTR,PTR,I32,P_I32);fn("module",PTR,PTR,PTR,I32,P_I32)
        fn("query",PTR,PTR,PTR,I32,I32,I32,PTR,I32,P_U64,P_I32)
        self.semget=self.d.rt_lsp_semcache_get;self.semget.restype=PTR;self.semget.argtypes=(PTR,I32,PTR,I32,P_I32)
        self.semput=self.d.rt_lsp_semcache_put;self.semput.restype=I32;self.semput.argtypes=(PTR,I32,PTR,I32,PTR,I32)
    def result(self,fn,*args):
        n=I32(-99);p=fn(*args,C.byref(n))
        if not p:return n.value,None
        try:return n.value,C.string_at(p,n.value)
        finally:self.free(p)
    def cache(self,manifest,compiler):
        a=os.fsencode(manifest);b=os.fsencode(compiler)
        n,p=self.result(self.cache_path,a,len(a),b,len(b));assert n>0 and p;return p
    def replace_file(self,h,path,source,module,imports,rows):
        p=path.encode();s=source.encode();m=module.encode();im=packed([i.encode() for i in imports]);digest=self.fingerprint(s,len(s))
        assert self.replace(h,p,len(p),digest,m,len(m),im,len(im),rows,len(rows))==0
        return digest
    def ask(self,h,q,offset=0,limit=100,exclude=()):
        q=q.encode();ex=packed([p.encode() for p in exclude]);total=U64(0)
        n,p=self.result(self.query,h,q,len(q),offset,limit,ex,len(ex),C.byref(total))
        return n,total.value,result_rows(p) if p is not None else None
    def source_list(self,h,m):
        m=m.encode();n,p=self.result(self.sources,h,m,len(m));assert n>=4 and p is not None;return strings(p)
    def import_list(self,h,p):
        p=p.encode();n,data=self.result(self.imports,h,p,len(p));return n,strings(data) if data else None
    def module_name(self,h,p):
        p=p.encode();n,data=self.result(self.module,h,p,len(p));return n,data.decode() if data is not None else None

def old_reader(lib,path,pipe):
    a=API(lib);h=a.open(path,len(path))
    try:
        assert h and a.status(h)==1
        pipe.send(a.ask(h,"Alpha")[2]);assert pipe.recv()=="changed"
        pipe.send(a.ask(h,"Alpha")[2])
    finally:a.close(h);pipe.close()

def racing_reader(lib,path,pipe):
    a=API(lib);pipe.send("ready");n=0
    while not pipe.poll():
        h=a.open(path,len(path))
        try:
            assert h and a.status(h)==1
            count=a.count(h);status,total,rows=a.ask(h,"race")
            assert status>=4 and count==total==1 and len(rows)==1 and rows[0][2].startswith("race")
            n+=1
        finally:a.close(h)
    assert pipe.recv()=="done";pipe.send(n);pipe.close()

def race(lib,root):
    a=API(lib);root=pathlib.Path(root);manifest=root/"Race.toml";manifest.write_text("[project]\nname='catalog'\n")
    cache=a.cache(manifest,lib);source=str(root/"race.vyx")
    h=a.open(cache,len(cache));assert a.begin(h)==0
    a.replace_file(h,source,"source0","race",[],row("race0",12))
    assert a.finish(h)==0 and a.save(h,cache,len(cache))==0;a.close(h)
    ctx=mp.get_context("spawn");parent,child=ctx.Pipe();p=ctx.Process(target=racing_reader,args=(str(lib),cache,child));p.start();child.close()
    try:
        assert parent.poll(15) and parent.recv()=="ready"
        for i in range(1,101):
            h=a.open(cache,len(cache))
            try:
                assert h and a.status(h)==1 and a.begin(h)==0
                a.replace_file(h,source,f"source{i}","race",[],row(f"race{i}",12))
                assert a.finish(h)==0 and a.save(h,cache,len(cache))==0
            finally:a.close(h)
        parent.send("done");assert parent.poll(15);reads=parent.recv();p.join(15);assert p.exitcode==0 and reads>0
        print(f"concurrent publication: 100 atomic writes, {reads} independent fresh snapshot reads PASS",flush=True)
    finally:
        if p.is_alive():p.terminate();p.join()
        parent.close()

def sem_reader(lib,cache,key,pipe):
    a=API(lib);pipe.send("ready");hits=0;misses=0
    while not pipe.poll():
        n,data=a.result(a.semget,cache,len(cache),key,len(key))
        if data is None:
            assert n==0;misses+=1
        else:
            assert n==len(data)==8192 and data in (b"A"*8192,b"B"*8192);hits+=1
    assert pipe.recv()=="done";pipe.send((hits,misses));pipe.close()

def semcache(lib,root):
    a=API(lib);root=pathlib.Path(root);manifest=root/"Semantic.toml";manifest.write_text("[project]\nname='semantic'\n")
    cache=a.cache(manifest,lib);d=pathlib.Path(os.fsdecode(cache)).parent
    def get(key):return a.result(a.semget,cache,len(cache),key,len(key))
    def put(key,value):return a.semput(cache,len(cache),key,len(key),value,len(value))
    key=b"exact\0URI\0source bytes";value=b"semantic index\0temporary map"
    assert get(key)==(0,None) and put(key,value)==1 and get(key)==(len(value),value)
    assert get(key+b"x")== (0,None)
    # Same hash slot, different exact key: never alias an unrelated result.
    slot=a.fingerprint(key,len(key))%8
    collision=next(k for i in range(1000) if (k:=f"other-{i}".encode())!=key and a.fingerprint(k,len(k))%8==slot)
    assert put(collision,b"other payload")==1 and get(collision)==(13,b"other payload") and get(key)==(0,None)
    # Deliberately alter stored key while retaining original fingerprint header.
    file=d/f"sem_{slot}.bin";raw=bytearray(file.read_bytes());raw[48]^=1;file.write_bytes(raw)
    assert get(collision)==(0,None) and put(collision,b"other payload")==1
    raw=bytearray(file.read_bytes());raw[-1]^=1;file.write_bytes(raw);assert get(collision)==(0,None)
    # Deterministic stale temp (simulates a previous process dying after writing).
    temp=d/f"sem_{slot}.tmp";temp.write_bytes(b"abandoned");assert put(collision,b"new")==1 and not temp.exists() and get(collision)==(3,b"new")
    assert put(b"empty",b"")==1 and get(b"empty")== (0,b"")
    # Oversized keys/payloads reject before dereferencing buffers, without allocating huge objects.
    assert a.semput(cache,len(cache),b"x",32*1024**2+1,b"y",1)==0
    assert a.semput(cache,len(cache),b"x",1,b"y",64*1024**2+1)==0
    assert a.semput(cache,len(cache),b"x",32*1024**2,b"y",64*1024**2)==0
    assert a.result(a.semget,cache,len(cache),b"x",32*1024**2+1)==(0,None)
    big=b"L"*(9*1024**2);assert put(b"large",big)==1 and get(b"large")== (len(big),big)
    assert (d/"sem_8.bin").exists()
    for i in range(60):assert put(f"slot-test-{i}".encode(),f"payload-{i}".encode())==1
    files=list(d.glob("sem_*.bin"));assert len(files)<=9
    assert sum(f.stat().st_size for f in files)<=128*1024**2
    assert all(f.stat().st_size<=(64*1024**2 if f.name=="sem_8.bin" else 8*1024**2) for f in files)
    # A concurrent reader sees atomic old/new values or a cache miss, never a partial payload.
    key=b"sem-race";assert put(key,b"A"*8192)==1
    ctx=mp.get_context("spawn");parent,child=ctx.Pipe();proc=ctx.Process(target=sem_reader,args=(str(lib),cache,key,child));proc.start();child.close()
    try:
        assert parent.poll(15) and parent.recv()=="ready"
        for i in range(100):assert put(key,(b"A" if i%2 else b"B")*8192)==1
        parent.send("done");assert parent.poll(15);hits,misses=parent.recv();proc.join(15)
        assert proc.exitcode==0 and hits>0
        print(f"typed semantic cache exact-key/collision/size/crash/atomic publication PASS ({hits} hits, {misses} transient misses)",flush=True)
    finally:
        if proc.is_alive():proc.terminate();proc.join()
        parent.close()

def correctness(lib,root):
    a=API(lib);root=pathlib.Path(root);manifest=root/"Vyx.toml";manifest.write_text("[project]\nname='catalog'\n")
    path=a.cache(manifest,lib);assert a.cache(manifest,lib)==path
    p1=str(root/"A.vyx");p2=str(root/"B.vyx");p3=str(root/"C.vyx")
    h=a.open(path,len(path));assert h and a.status(h)==0 and a.begin(h)==0
    arows=row("alpha",12,1,4)+row("AlphaBeta",23,2,1)
    d1=a.replace_file(h,p1,"version01","core",["dep","dep2"],arows)
    shards=set(pathlib.Path(os.fsdecode(path)).parent.glob("*.shard"));assert len(shards)==1;asfile=next(iter(shards))
    d2=a.replace_file(h,p2,"version02","dep",["core"],row("xAlpha",12,3,2)+row("ALPHA",12,4,0))
    d3=a.replace_file(h,p3,"version03","",[],row("z",23,5,2))
    assert a.finish(h)==0 and a.save(h,path,len(path))==0 and a.status(h)==1 and a.dirty(h)==0
    assert a.files(h)==3 and a.count(h)==5 and a.kind_count(h,12)==3 and a.kind_count(h,23)==2
    f,t,total=U64(),U64(),U64();assert a.counts(h,C.byref(f),C.byref(t),C.byref(total))==0 and (f.value,t.value,total.value)==(3,2,5)
    assert a.source_list(h,"core")==[p1] and a.source_list(h,"dep")==[p2] and a.source_list(h,"")==[p1,p2,p3]
    assert a.import_list(h,p1)[1]==["dep","dep2"] and a.import_list(h,p3)[1]==[] and a.import_list(h,"unknown")[0]==-1
    assert a.module_name(h,p2)==(3,"dep") and a.module_name(h,p3)==(0,"") and a.module_name(h,"unknown")[0]==-1
    expected=["alpha","ALPHA","AlphaBeta","xAlpha"]
    n,count,res=a.ask(h,"Alpha");assert count==4 and [r[2] for r in res]==expected
    assert [r[2] for r in a.ask(h,"alpha",1,2)[2]]==expected[1:3]
    assert a.ask(h,"alpha",4,2)[1:]==(4,[])
    assert a.ask(h,"alpha",0,1,[p1])[1:]==(2,[x for x in res if x[0]==p2][:1])
    assert a.ask(h,"",0,0)[1:]==(5,[]) and a.ask(h,"never")[1:]==(0,[])
    assert a.ask(h,"a",0,50)[1]==4
    a.close(h);cache=pathlib.Path(os.fsdecode(path));snapshot=cache.read_bytes()
    # Unchanged refresh hashes content and validates shard checksums without rewriting.
    h=a.open(path,len(path));assert h and a.status(h)==1 and a.begin(h)==0
    for p,d in [(p1,d1),(p2,d2),(p3,d3)]:
        b=p.encode();assert a.touch(h,b,len(b),d)==1
    assert a.finish(h)==0 and a.dirty(h)==0 and a.save(h,path,len(path))==0 and cache.read_bytes()==snapshot
    a.close(h)
    # Independent process keeps old manifest/shard view after atomic publication.
    ctx=mp.get_context("spawn");parent,child=ctx.Pipe();proc=ctx.Process(target=old_reader,args=(str(lib),path,child));proc.start();child.close()
    assert parent.poll(15);before=parent.recv();assert [r[2] for r in before]==expected
    h=a.open(path,len(path));assert a.begin(h)==0
    b=p1.encode();assert a.touch(h,b,len(b),d1+1)==0
    a.replace_file(h,p1,"version04","core",["dep"],row("newAlpha",12,6,1))
    b=p2.encode();assert a.touch(h,b,len(b),d2)==1
    # Dropping C prunes metadata but immutable old shard remains readable.
    assert a.finish(h)==0 and a.save(h,path,len(path))==0;a.close(h)
    parent.send("changed");assert parent.poll(15);assert parent.recv()==before
    proc.join(15);assert proc.exitcode==0;parent.close()
    h=a.open(path,len(path));assert a.files(h)==2 and [r[2] for r in a.ask(h,"Alpha")[2]]==["ALPHA","newAlpha","xAlpha"]
    a.close(h)
    # Corrupting current referenced shard causes safe cache miss, not stale data.
    h=a.open(path,len(path));assert a.begin(h)==0
    b=p2.encode();assert a.touch(h,b,len(b),d2)==1
    a.close(h)
    d2files=[s for s in cache.parent.glob("*.shard") if f"_{d2:016x}_" in s.name];assert len(d2files)==1
    bad=d2files[0];payload=bytearray(bad.read_bytes());payload[-1]^=0x40;bad.write_bytes(payload)
    h=a.open(path,len(path));assert a.begin(h)==0 and a.touch(h,b,len(b),d2)==0 and a.ask(h,"ALPHA")[0]==-1
    a.replace_file(h,p2,"version02","dep",["core"],row("xAlpha",12,3,2)+row("ALPHA",12,4,0))
    assert a.ask(h,"ALPHA")[1]==3;a.close(h)
    # Invalid manifest is explicitly reported and may be rebuilt.
    broken=bytearray(cache.read_bytes());broken[-1]^=1;cache.write_bytes(broken)
    h=a.open(path,len(path));assert h and a.status(h)==-1 and a.files(h)==0 and a.begin(h)==0
    a.replace_file(h,p1,"recovered","core",[],row("Recovered",12))
    assert a.finish(h)==0 and a.save(h,path,len(path))==0 and a.status(h)==1;a.close(h)
    h=a.open(path,len(path));assert a.status(h)==1 and a.files(h)==1 and a.ask(h,"Recovered")[1]==1;a.close(h)
    print("native catalog correctness: persistence, exact/prefix/substr, paging, exclusions, module/imports, immutable cross-process snapshot, corruption repair PASS",flush=True)


def benchmark(lib,root,pairs):
    a=API(lib);root=pathlib.Path(root);manifest=root/"Scale.toml";manifest.write_text("[project]\nname='scale'\n")
    cache=a.cache(manifest,lib);h=a.open(cache,len(cache));assert h and a.begin(h)==0
    digests=[];start=time.perf_counter();source_root=root/"src"
    for first in range(0,pairs,1000):
        p=str(source_root/f"mod_{first//1000:04}.vyx");m=f"mod_{first//1000:04}"
        data=bytearray();index=0
        for i in range(first,min(pairs,first+1000)):
            data.extend(row(f"T{i:07}",23,index,0));data.extend(row("value",8,index,12));data.extend(row(f"f{i:07}",12,index+1,0));index+=2
        digests.append((p,a.replace_file(h,p,f"source contents {first}",m,["foundation"],bytes(data))))
    assert a.finish(h)==0 and a.save(h,cache,len(cache))==0;build=time.perf_counter()-start
    a.close(h);start=time.perf_counter();h=a.open(cache,len(cache));opened=time.perf_counter()-start
    assert a.status(h)==1 and a.kind_count(h,12)==pairs and a.kind_count(h,23)==pairs
    start=time.perf_counter();n,total,res=a.ask(h,f"f{pairs-1:07}",0,100);exact=time.perf_counter()-start
    assert total==1 and res[0][2]==f"f{pairs-1:07}"
    start=time.perf_counter();n,total,res=a.ask(h,"f",pairs-10,10);page=time.perf_counter()-start
    assert total==pairs and res[-1][2]==f"f{pairs-1:07}"
    a.close(h);h=a.open(cache,len(cache));assert a.status(h)==1 and a.begin(h)==0;start=time.perf_counter()
    for p,d in digests:
        b=p.encode();assert a.touch(h,b,len(b),d)==1
    assert a.finish(h)==0 and a.dirty(h)==0;refresh=time.perf_counter()-start;a.close(h)
    size=sum(p.stat().st_size for p in pathlib.Path(os.fsdecode(cache)).parent.glob("*") if p.is_file())
    print(f"storage-only benchmark {pairs} functions + {pairs} types + {pairs} members: build {build:.3f}s; reopen {opened:.4f}s; exact {exact:.4f}s; last page {page:.4f}s; unchanged validation {refresh:.3f}s; files {len(digests)}; disk {size} bytes",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--library",required=True,type=pathlib.Path);parser.add_argument("--pairs",type=int,default=0)
    args=parser.parse_args();lib=args.library.resolve()
    with tempfile.TemporaryDirectory(prefix="vyx-catalog-native-") as root:
        # Ensure helper writes only into this owned isolated temp directory.
        for name in ("TMPDIR","TEMP","TMP"):os.environ[name]=root
        correctness(lib,root)
        race(lib,root)
        semcache(lib,root)
        if args.pairs:assert args.pairs>=10;benchmark(lib,root,args.pairs)
