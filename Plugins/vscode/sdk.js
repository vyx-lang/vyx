'use strict';
const fs=require('node:fs'),fsp=fs.promises,path=require('node:path'),crypto=require('node:crypto'),zlib=require('node:zlib');
const {Readable,Transform}=require('node:stream'),{pipeline}=require('node:stream/promises');
const API='https://api.github.com/repos/vyx-lang/vyx/releases';
const MAX_DOWNLOAD=512*1024*1024,MAX_UNPACKED=1024*1024*1024,MAX_ENTRIES=12000;
function platformAsset(platform=process.platform,arch=process.arch){
 const ids={'win32-x64':'windows-x86_64','linux-x64':'linux-x86_64','darwin-x64':'macos-x86_64','darwin-arm64':'macos-arm64'};
 const id=ids[platform+'-'+arch];if(!id)throw Error('No official Vyx SDK asset for '+platform+'/'+arch+'. Choose a local compiler.');
 return 'vyxc-'+id+'.tar.gz';
}
function checkCancel(signal){if(signal?.aborted)throw Error('Vyx SDK installation cancelled.');}
function validUrl(value,api=false){
 const u=new URL(value),allowed=api?['api.github.com']:['github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'];
 if(u.protocol!=='https:'||u.port||u.username||u.password||!allowed.includes(u.hostname))throw Error('Unexpected SDK download host: '+u.hostname);
 return u.href;
}
async function request(url,signal,api=false,fetcher=fetch,method='GET'){
 for(let n=0;n<8;n++){
  checkCancel(signal);url=validUrl(url,api);
  const r=await fetcher(url,{signal,method,redirect:'manual',headers:{'User-Agent':'Vyx-VSCode-Extension','Accept':api?'application/vnd.github+json':'application/octet-stream'}});
  if([301,302,303,307,308].includes(r.status)){const next=r.headers.get('location');await r.body?.cancel();if(!next)throw Error('GitHub redirect had no location');url=new URL(next,url).href;continue;}
  if(!r.ok){await r.body?.cancel();const error=Error('Official GitHub request failed (HTTP '+r.status+').');error.status=r.status;throw error;}
  return r;
 }throw Error('Too many GitHub redirects');
}
async function bounded(r,limit,signal){
 const chunks=[];let size=0;
 for await(const c of Readable.fromWeb(r.body)){checkCancel(signal);size+=c.length;if(size>limit)throw Error('GitHub response too large');chunks.push(c);}
 return Buffer.concat(chunks).toString('utf8');
}
async function latestFallback(signal,fetcher=fetch,platform=process.platform,arch=process.arch){
 const latest='https://github.com/vyx-lang/vyx/releases/latest';
 const response=await fetcher(latest,{signal,method:'GET',redirect:'manual',headers:{'User-Agent':'Vyx-VSCode-Extension'}});
 const location=response.headers.get('location');await response.body?.cancel();
 const match=/^https:\/\/github\.com\/vyx-lang\/vyx\/releases\/tag\/(build-[a-f0-9]{40})$/.exec(location||'');
 if(![301,302,303,307,308].includes(response.status)||!match)throw Error('Could not verify official Latest release redirect.');
 const tag=match[1],name=platformAsset(platform,arch),assets=[];
 for(const file of [name,name+'.sha256']){
  const browser_download_url='https://github.com/vyx-lang/vyx/releases/download/'+tag+'/'+file;
  const head=await request(browser_download_url,signal,false,fetcher,'HEAD'),value=head.headers.get('content-length');
  await head.body?.cancel();
  if(!value||!/^\d+$/.test(value))throw Error('Official release did not provide the SDK asset size.');
  assets.push({name:file,size:Number(value),browser_download_url});
 }
 return [{tag_name:tag,name:'Official Latest '+tag,assets,sidecarOnly:true}];
}
async function releases(latest,signal,fetcher=fetch){
 try{
  const data=JSON.parse(await bounded(await request(API+(latest?'/latest':'?per_page=50'),signal,true,fetcher),8*1024*1024,signal));
  return (latest?[data]:data).filter(x=>x&&!x.draft&&Array.isArray(x.assets));
 }catch(e){if(latest&&[403,429].includes(e.status))return latestFallback(signal,fetcher);throw e;}
}
function digestValue(asset){
 if(asset.digest==null)return undefined;
 if(!/^sha256:[0-9a-f]{64}$/i.test(asset.digest))throw Error('Unsupported or invalid GitHub asset digest');
 return asset.digest.slice(7).toLowerCase();
}
function releaseAsset(release,name){
 const asset=release.assets.find(x=>x.name===name);
 if(!asset)throw Error('Official release does not contain '+name);
 if(!Number.isSafeInteger(asset.size)||asset.size<=0||asset.size>MAX_DOWNLOAD)throw Error('Invalid SDK asset size');
 const tag=release.tag_name;
 if(!/^build-[a-f0-9]{40}$/.test(tag))throw Error('Not an official Vyx compiler build release');
 const expected='https://github.com/vyx-lang/vyx/releases/download/'+tag+'/'+name;
 if(asset.browser_download_url!==expected)throw Error('Unexpected release asset URL');
 digestValue(asset);return asset;
}
function checksumText(text,name){
 const match=/^([0-9a-f]{64}) [ *]([^\r\n]+)\r?\n?$/i.exec(text);
 if(!match||match[2]!==name)throw Error('Invalid official SHA-256 sidecar');
 return match[1].toLowerCase();
}
function safeParts(name){
 if(name==='.'||name==='./')return [];
 name=name.replace(/^\.\//,'').replace(/\/$/,'');
 const parts=name.split('/');
 if(parts.length>32||name.length>512||parts.some(p=>!p||p==='.'||p==='..'||p.length>100||/[\\:<>"|?*\x00-\x1f\x7f]/.test(p)||/[ .]$/.test(p)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(p)))throw Error('Unsafe archive path: '+name);
 return parts;
}
function octal(buf){const s=buf.toString('ascii').replace(/\0/g,'').trim();if(!/^[0-7]+$/.test(s))throw Error('Invalid tar number');const n=parseInt(s,8);if(!Number.isSafeInteger(n))throw Error('Tar number too large');return n;}
function tarString(buf){const i=buf.indexOf(0);if(i>=0&&buf.subarray(i).some(x=>x!==0))throw Error('Invalid tar string');const s=buf.subarray(0,i<0?buf.length:i).toString('utf8');if(s.includes('\uFFFD'))throw Error('Invalid archive filename encoding');return s;}
async function extractTar(file,root,signal,limits={}){
 const maxBytes=limits.bytes??MAX_UNPACKED,maxEntries=limits.entries??MAX_ENTRIES;
 const stream=fs.createReadStream(file).pipe(zlib.createGunzip());
 const iterator=stream[Symbol.asyncIterator]();let remainder=Buffer.alloc(0),total=0,entries=0,zero=0;
 async function read(n,optional=false){
  const out=Buffer.alloc(n);let used=0;
  while(used<n){checkCancel(signal);if(!remainder.length){const x=await iterator.next();if(x.done){if(optional&&used===0)return null;throw Error('Truncated tar archive');}remainder=x.value;}
   const take=Math.min(n-used,remainder.length);remainder.copy(out,used,0,take);remainder=remainder.subarray(take);used+=take;total+=take;if(total>maxBytes)throw Error('Unpacked SDK exceeds size limit');}
  return out;
 }
 const names=new Map();
 try{
  for(;;){
   let h=await read(512,true);if(h===null){if(zero<2)throw Error('Missing tar terminator');break;}
   if(h.every(x=>x===0)){zero++;continue;}
   if(zero)throw Error('Unexpected data after tar terminator');
   if(++entries>maxEntries)throw Error('Too many archive entries');
   const mode=octal(h.subarray(100,108)),size=octal(h.subarray(124,136)),stored=octal(h.subarray(148,156));
   const check=Buffer.from(h);check.fill(32,148,156);if(check.reduce((a,b)=>a+b,0)!==stored)throw Error('Invalid tar header checksum');
   const type=h[156];if(type!==0&&type!==48&&type!==53)throw Error('Archive links, special files and extensions are not supported');
   const prefix=tarString(h.subarray(345,500)),name=tarString(h.subarray(0,100));
   const parts=safeParts((prefix?prefix+'/':'')+name),dir=type===53;
   if(!parts.length){if(!dir||size!==0)throw Error('Invalid archive root');continue;}
   for(let i=1;i<=parts.length;i++){
    const rel=parts.slice(0,i).join('/'),key=rel.toLowerCase(),prior=names.get(key),isDir=i<parts.length||dir;
    if(prior&&(prior.rel!==rel||prior.dir!==isDir||(!isDir)))throw Error('Conflicting archive entry: '+rel);
    if(!prior)names.set(key,{rel,dir:isDir});
    if(isDir&&!prior)await fsp.mkdir(path.join(root,...parts.slice(0,i)),{mode:0o755});
   }
   const dest=path.join(root,...parts);
   if(dir){if(size!==0)throw Error('Directory has data');continue;}
   if(size>maxBytes-total)throw Error('Archive entry exceeds size limit');
   const handle=await fsp.open(dest,'wx',mode&0o111?0o755:0o644);
   try{let left=size;while(left){const b=await read(Math.min(left,64*1024));await handle.writeFile(b);left-=b.length;}}finally{await handle.close();}
   const padding=(512-size%512)%512;if(padding)await read(padding);
  }
 }finally{stream.destroy();}
}
async function verifyBinary(root,platform=process.platform,arch=process.arch){
 const suffix=platform==='win32'?'.exe':'',native=path.join(root,'bin','vyxc-native'+suffix),entry=path.join(root,'bin','vyxc'+suffix);
 for(const f of [native,entry])if(!(await fsp.stat(f)).isFile())throw Error('Missing compiler SDK executable');
 const fh=await fsp.open(native,'r');let b;
 try{b=Buffer.alloc(4096);const {bytesRead}=await fh.read(b);b=b.subarray(0,bytesRead);}finally{await fh.close();}
 let valid=false;
 if(platform==='win32'&&b.length>=64&&b.toString('ascii',0,2)==='MZ'){const offset=b.readUInt32LE(60);valid=offset+6<=b.length&&b.toString('hex',offset,offset+4)==='50450000'&&b.readUInt16LE(offset+4)===(arch==='x64'?0x8664:0xaa64);}
 else if(platform==='linux'&&b.length>=20&&b.toString('hex',0,6)==='7f454c460201')valid=b.readUInt16LE(18)===(arch==='x64'?62:183);
 else if(platform==='darwin'&&b.length>=8&&b.readUInt32LE(0)===0xfeedfacf)valid=b.readUInt32LE(4)===(arch==='x64'?0x01000007:0x0100000c);
 if(!valid)throw Error('SDK native executable does not match current OS/architecture');
 return entry;
}
async function install(release,storage,signal,progress=()=>{},options={}){
 const platform=options.platform??process.platform,arch=options.arch??process.arch,fetcher=options.fetcher??fetch,name=platformAsset(platform,arch);
 const asset=releaseAsset(release,name),sidecar=releaseAsset(release,name+'.sha256');
 if(sidecar.size>4096)throw Error('SHA-256 sidecar too large');
 const sideText=await bounded(await request(sidecar.browser_download_url,signal,false,fetcher),4096,signal);
 if(Buffer.byteLength(sideText)!==sidecar.size)throw Error('SHA-256 sidecar size mismatch');
 const sideDigest=digestValue(sidecar);if(sideDigest&&crypto.createHash('sha256').update(sideText).digest('hex')!==sideDigest)throw Error('SHA-256 sidecar digest mismatch');
 const hash=checksumText(sideText,name),apiHash=digestValue(asset);if(apiHash&&apiHash!==hash)throw Error('GitHub digest and published SHA-256 disagree');
 await fsp.mkdir(storage,{recursive:true});
 const stage=await fsp.mkdtemp(path.join(storage,'.install-')),archive=path.join(stage,'sdk.tar.gz'),tree=path.join(stage,'sdk');
 try{
  const r=await request(asset.browser_download_url,signal,false,fetcher),hasher=crypto.createHash('sha256');let received=0;
  const meter=new Transform({transform(chunk,_,callback){received+=chunk.length;if(received>asset.size||received>MAX_DOWNLOAD)return callback(Error('SDK download exceeds expected size'));hasher.update(chunk);progress(received/asset.size*70);callback(null,chunk);}});
  await pipeline(Readable.fromWeb(r.body),meter,fs.createWriteStream(archive,{flags:'wx'}),{signal});
  if(received!==asset.size||hasher.digest('hex')!==hash)throw Error('SDK download SHA-256/size verification failed');
  checkCancel(signal);await fsp.mkdir(tree);await extractTar(archive,tree,signal);progress(90);
  await verifyBinary(tree,platform,arch);
  const version=await fsp.readFile(path.join(tree,'version.txt'),'utf8');
  if(!version.includes('commit-hash: '+release.tag_name.slice(6)))throw Error('SDK version does not match official release tag');
  const resultDir=path.join(storage,release.tag_name+'-'+hash.slice(0,12)+'-'+crypto.randomUUID());
  checkCancel(signal);await fsp.rename(tree,resultDir);progress(100);
  return path.join(resultDir,'bin','vyxc'+(platform==='win32'?'.exe':''));
 }finally{await fsp.rm(stage,{recursive:true,force:true});}
}
module.exports={platformAsset,releases,releaseAsset,checksumText,safeParts,extractTar,verifyBinary,install,request,latestFallback};
