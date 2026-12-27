'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto'),zlib=require('node:zlib'),{Readable}=require('node:stream');
const sdk=require('../sdk'),tag='build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d';
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const url=name=>'https://github.com/vyx-lang/vyx/releases/download/'+tag+'/'+name;
function header(name,type='0',size=0){
 const h=Buffer.alloc(512);h.write(name);h.write('0000755\0',100);h.write('0000000\0',108);h.write('0000000\0',116);h.write(size.toString(8).padStart(11,'0')+'\0',124);h.write('00000000000\0',136);h.fill(32,148,156);h.write(type,156);h.write('ustar\0',257);h.write('00',263);h.write(h.reduce((a,b)=>a+b,0).toString(8).padStart(6,'0')+'\0 ',148);return h;
}
function tar(...entries){return zlib.gzipSync(Buffer.concat([...entries,Buffer.alloc(1024)]));}
function releaseFor(name,data){
 const sum=sha(data),side=Buffer.from(sum+'  '+name+'\n'),assets=[{name,size:data.length,digest:'sha256:'+sum,browser_download_url:url(name)},{name:name+'.sha256',size:side.length,digest:'sha256:'+sha(side),browser_download_url:url(name+'.sha256')}];
 return {release:{tag_name:tag,assets},side,fetcher:async u=>new Response(u.endsWith('.sha256')?side:data)};
}
test('exact supported release host assets, secure URLs and checksums',async()=>{
 assert.equal(sdk.platformAsset('darwin','arm64'),'vyxc-macos-arm64.tar.gz');assert.throws(()=>sdk.platformAsset('linux','arm64'));assert.throws(()=>sdk.platformAsset('win32','arm64'));
 assert.throws(()=>sdk.safeParts('../escape'));assert.throws(()=>sdk.safeParts('foo/../../x'));assert.throws(()=>sdk.safeParts('C:/foo'));assert.throws(()=>sdk.safeParts('foo/CON.txt'));assert.throws(()=>sdk.safeParts('a\\b'));assert.throws(()=>sdk.safeParts('a//b'));
 assert.throws(()=>sdk.checksumText('a'.repeat(64)+'  other\n','sdk'));
 await assert.rejects(sdk.request('https://github.com/vyx-lang/vyx/releases/download/x/a',undefined,false,async()=>new Response(null,{status:302,headers:{location:'https://evil.example/a'}})),/Unexpected SDK download host/);
});
test('strict tar rejects traversal, symlink, hardlink, malformed zip, duplicates, limits',async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'vyx-sdk-bad-'));
 try{for(const [i,bytes] of [tar(header('../outside')),tar(header('symlink','2')),tar(header('hardlink','1')),Buffer.from('PK\x03\x04fakezip'),tar(header('Case'),header('case')),tar(header('same'),header('same')),tar(header('/absolute')),tar(header('fifo','6'))].entries()){
  const archive=path.join(root,'bad'+i),dest=path.join(root,'dest'+i);fs.mkdirSync(dest);fs.writeFileSync(archive,bytes);await assert.rejects(sdk.extractTar(archive,dest));}
  const archive=path.join(root,'limit'),dest=path.join(root,'limit-dir');fs.mkdirSync(dest);fs.writeFileSync(archive,tar(header('a'),header('b')));await assert.rejects(sdk.extractTar(archive,dest,undefined,{entries:1}),/Too many/);
 }finally{fs.rmSync(root,{recursive:true,force:true});}
});
test('bad hash, wrong platform and cancellation leave no installed SDK',async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'vyx-sdk-fail-')),name=sdk.platformAsset('linux','x64'),data=tar(header('fake'));
 try{const {release,side,fetcher}=releaseFor(name,data);
 await assert.rejects(sdk.install(release,root,undefined,()=>{},{platform:'linux',arch:'x64',fetcher:async u=>new Response(u.endsWith('.sha256')?side:Buffer.alloc(data.length))}),/verification failed/);
 await assert.rejects(sdk.install(release,root,undefined,()=>{},{platform:'linux',arch:'x64',fetcher}));
 const ctl=new AbortController();ctl.abort();await assert.rejects(sdk.install(release,root,ctl.signal,()=>{},{platform:'linux',arch:'x64',fetcher}),/cancelled/);
 assert.deepEqual(fs.readdirSync(root),[]);
 }finally{fs.rmSync(root,{recursive:true,force:true});}
});
test('official release Windows and Linux verified archives and installed compiler binary', {skip:!process.env.VYX_SDK_ARCHIVES},async()=>{
 const fixtures=process.env.VYX_SDK_ARCHIVES;
 for(const [platform,name,size,hash,sidehash] of [
 ['win32','vyxc-windows-x86_64.tar.gz',29566403,'0156b1bb73720b922faf9f5690319f890a01ce6572a7350701970850aac6d680','003bd89fdfb07ebf301596ec09236d57cf7ae6323ab5864dbda6f37532475345'],
 ['linux','vyxc-linux-x86_64.tar.gz',23440126,'849059c754859836065c2acf72f714696d60219a59438e61a57dca9e19fe8285','86038a4d1260ba92a57c5beb0260ca8b5880f1942eb389487c469c2dc237e76a']]){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'vyx-sdk-good-'));
 try{
  const data=fs.readFileSync(path.join(fixtures,name));assert.equal(data.length,size);assert.equal(sha(data),hash);
  const {release,side,fetcher}=releaseFor(name,data);assert.equal(sha(side),sidehash);
  const entry=await sdk.install(release,root,undefined,()=>{},{platform,arch:'x64',fetcher});
  assert.ok(fs.statSync(entry).isFile());assert.equal(fs.readdirSync(root).length,1);
  assert.ok((await sdk.verifyBinary(path.dirname(path.dirname(entry)),platform,'x64'))===entry);
  await assert.rejects(sdk.verifyBinary(path.dirname(path.dirname(entry)),platform,'arm64'));
 }finally{fs.rmSync(root,{recursive:true,force:true});}
 }
});


test('anonymous Latest fallback validates official redirect and asset sizes',async()=>{
 const asset=sdk.platformAsset();
 const fake=async(u,options)=>{if(u.startsWith('https://api.github.com'))return new Response(null,{status:403});if(u.endsWith('/latest'))return new Response(null,{status:302,headers:{location:'https://github.com/vyx-lang/vyx/releases/tag/'+tag}});assert.equal(options.method,'HEAD');return new Response(null,{headers:{'content-length':u.endsWith('.sha256')?'93':'12345'}});};
 const [release]=await sdk.releases(true,undefined,fake);assert.equal(release.tag_name,tag);assert.equal(release.sidecarOnly,true);assert.equal(sdk.releaseAsset(release,asset).size,12345);
 await assert.rejects(sdk.releases(false,undefined,fake),/HTTP 403/);
 await assert.rejects(sdk.latestFallback(undefined,async()=>new Response(null,{status:302,headers:{location:'https://github.com/other/vyx/releases/tag/'+tag}})),/verify official/);
});
