#!/usr/bin/python3
import sys,os,json,subprocess,threading
exe=os.environ['VYX_HOST_REAL_COMPILER']; log=os.environ['VYX_HOST_TRACE']
process=subprocess.Popen([exe,*sys.argv[1:]],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
lock=threading.Lock()
def pump(inp,out,direction):
 try:
  while True:
   header=[]
   while True:
    line=inp.readline()
    if not line:return
    header.append(line)
    if line==b'\r\n':break
   n=next(int(x.split(b':',1)[1]) for x in header if x.lower().startswith(b'content-length:'))
   body=inp.read(n)
   if len(body)!=n:return
   with lock:
    with open(log,'a',encoding='utf-8') as f:f.write(json.dumps({'direction':direction,'msg':json.loads(body)},ensure_ascii=False)+'\n')
   out.write(b''.join(header)+body);out.flush()
 except (BrokenPipeError,ValueError,OSError):pass
 finally:
  if direction=='client':
   try:out.close()
   except OSError:pass
threading.Thread(target=pump,args=(sys.stdin.buffer,process.stdin,'client'),daemon=True).start()
pump(process.stdout,sys.stdout.buffer,'server');sys.exit(process.wait())
