#!/usr/bin/python3
import os,sys,subprocess,threading
from pathlib import Path
real=os.environ["VYX_HOST_REAL_COMPILER"]; args=sys.argv[1:]
if not args or args[0] not in ("build","run"):os.execv(real,[real,*args])
root=Path(os.environ["VYX_PROGRESS_CAPTURE"]); verb=args[0]
proc=subprocess.Popen([real,*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
def pump(stream,output,name):
 with (root/(verb+"."+name)).open("wb") as log:
  while True:
   data=stream.read1(4096)
   if not data:return
   log.write(data);log.flush();output.write(data);output.flush()
threads=[threading.Thread(target=pump,args=(proc.stdout,sys.stdout.buffer,"stdout")),threading.Thread(target=pump,args=(proc.stderr,sys.stderr.buffer,"stderr"))]
for t in threads:t.start()
rc=proc.wait()
for t in threads:t.join()
(root/(verb+".exit")).write_text(str(rc));sys.exit(rc)
