package org.vyxlang.jetbrains;
import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermission;
import java.security.*;
import java.time.Duration;
import java.util.*;
import java.util.zip.*;
import com.intellij.openapi.progress.ProgressIndicator;

/** Official release acquisition. Never executes downloaded programs. */
public final class VyxSdkManager {
 static final String API="https://api.github.com/repos/vyx-lang/vyx/releases";
 static final long DOWNLOAD_LIMIT=512L<<20, EXTRACT_LIMIT=2L<<30;
 static final int ENTRY_LIMIT=40000;
 public record Asset(String name,URI url,long size,String digest){}
 public record Release(String tag,String name,Asset archive,Asset checksum){public boolean sidecarOnly(){return archive.digest.isBlank()&&checksum.digest.isBlank();}public String toString(){return name+" ("+tag+")"+(sidecarOnly()?" [official sidecar verification]":"");}}
 @FunctionalInterface interface Transport {InputStream fetch(URI uri,ProgressIndicator monitor)throws Exception;}
 public static String host(){String os=System.getProperty("os.name").toLowerCase(Locale.ROOT),arch=System.getProperty("os.arch").toLowerCase(Locale.ROOT);String a=switch(arch){case "amd64","x86_64"->"x86_64";case "aarch64","arm64"->"arm64";default->throw new IllegalArgumentException("Unsupported architecture: "+arch);};return (os.contains("win")?"windows":os.contains("mac")?"macos":os.contains("linux")?"linux":"unsupported")+"-"+a;}
 private static void check(ProgressIndicator p){if(p!=null)p.checkCanceled();}
 private static boolean trusted(URI u){return "https".equals(u.getScheme())&&u.getUserInfo()==null&&(u.getPort()==-1||u.getPort()==443)&&Set.of("api.github.com","github.com","release-assets.githubusercontent.com","objects.githubusercontent.com").contains(u.getHost());}
 private static javax.net.ssl.HttpsURLConnection connection(URI url)throws IOException{
   if(!trusted(url))throw new IOException("Untrusted GitHub endpoint");
   var connection=(javax.net.ssl.HttpsURLConnection)url.toURL().openConnection();
   connection.setConnectTimeout(15000);connection.setReadTimeout(15000);connection.setInstanceFollowRedirects(false);connection.setRequestProperty("User-Agent","Vyx-JetBrains-SDK");return connection;
 }
 static InputStream fetch(URI url,ProgressIndicator p)throws Exception{
   for(int i=0;i<6;i++){check(p);if(!trusted(url))throw new IOException("Untrusted GitHub download endpoint");
     var connection=connection(url);connection.setRequestProperty("Accept","application/vnd.github+json");
     int status=connection.getResponseCode();if(status==200){var stream=connection.getInputStream();return new FilterInputStream(stream){@Override public void close()throws IOException{try{super.close();}finally{connection.disconnect();}}};}
     String redirect=connection.getHeaderField("Location");connection.disconnect();if(status>=300&&status<400&&redirect!=null){url=url.resolve(redirect);continue;}throw new IOException("GitHub returned HTTP "+status);   }throw new IOException("Too many redirects");
 }
 private static byte[] small(URI url,int limit,ProgressIndicator p)throws Exception{try(var in=fetch(url,p)){byte[] data=in.readNBytes(limit+1);if(data.length>limit)throw new IOException("Response exceeds limit");check(p);return data;}}
 static Asset asset(JsonObject a){return new Asset(a.get("name").getAsString(),URI.create(a.get("browser_download_url").getAsString()),a.get("size").getAsLong(),a.has("digest")&&!a.get("digest").isJsonNull()?a.get("digest").getAsString():"");}
 static Release release(JsonObject r,String host)throws IOException{
   if(r.has("draft")&&r.get("draft").getAsBoolean())return null;
   Map<String,Asset> assets=new HashMap<>();for(JsonElement e:r.getAsJsonArray("assets")){Asset a=asset(e.getAsJsonObject());if(assets.put(a.name,a)!=null)throw new IOException("Duplicate release asset");}
   for(String suffix:List.of(".tar.gz",".zip")){
     Asset archive=assets.get("vyxc-"+host+suffix),sum=assets.get("vyxc-"+host+suffix+".sha256");
     if(archive!=null&&sum!=null){String tag=r.get("tag_name").getAsString();if(!tag.matches("[A-Za-z0-9._/-]{1,128}")||tag.contains(".."))throw new IOException("Invalid release tag");for(Asset item:List.of(archive,sum)){if(!trusted(item.url)||!item.url.getHost().equals("github.com")||!item.url.getPath().equals("/vyx-lang/vyx/releases/download/"+tag+"/"+item.name)||item.url.getQuery()!=null||item.url.getFragment()!=null)throw new IOException("Release asset is not the expected official download");if(!item.digest.matches("(?i)sha256:[a-f0-9]{64}"))throw new IOException("GitHub asset SHA-256 digest is unavailable");}return new Release(tag,r.get("name").isJsonNull()?tag:r.get("name").getAsString(),archive,sum);}
   }return null;
 }
 static String latestTag(URI location)throws IOException{
   if(!trusted(location)||!location.getHost().equals("github.com")||location.getQuery()!=null||location.getFragment()!=null)throw new IOException("Invalid official Latest redirect");
   var m=java.util.regex.Pattern.compile("^/vyx-lang/vyx/releases/tag/(build-[0-9a-f]{40})$").matcher(location.getPath());
   if(!m.matches())throw new IOException("Latest redirect is not the official Vyx compiler release");return m.group(1);
 }
 private static String fallbackTag(ProgressIndicator p)throws Exception{
   check(p);URI latest=URI.create("https://github.com/vyx-lang/vyx/releases/latest");var c=connection(latest);try{c.setRequestMethod("HEAD");int status=c.getResponseCode();if(status!=302&&status!=301&&status!=307&&status!=308)throw new IOException("GitHub Latest returned HTTP "+status);String next=c.getHeaderField("Location");if(next==null)throw new IOException("Missing Latest redirect");return latestTag(latest.resolve(next));}finally{c.disconnect();}
 }
 private static long headSize(URI url,ProgressIndicator p)throws Exception{
   for(int i=0;i<6;i++){check(p);var c=connection(url);try{c.setRequestMethod("HEAD");int status=c.getResponseCode();if(status==200){long size=c.getContentLengthLong();if(size<=0)throw new IOException("Missing official asset Content-Length");return size;}
     if(status>=300&&status<400){String next=c.getHeaderField("Location");if(next==null)throw new IOException("Missing official asset redirect");url=url.resolve(next);if(!trusted(url))throw new IOException("Untrusted asset redirect");continue;}
     throw new IOException("Official asset HEAD returned HTTP "+status);
   }finally{c.disconnect();}}
   throw new IOException("Too many official asset redirects");
 }
 static Release latestFallback(ProgressIndicator p)throws Exception{
   String tag=fallbackTag(p);String stem="https://github.com/vyx-lang/vyx/releases/download/"+tag+"/";
   Exception last=null;
   for(String extension:List.of(".tar.gz",".zip")){
     String name="vyxc-"+host()+extension;URI packageUri=URI.create(stem+name),checksumUri=URI.create(stem+name+".sha256");
     try{long size=headSize(packageUri,p),side=headSize(checksumUri,p);if(size>DOWNLOAD_LIMIT||side>4096)throw new IOException("Official asset size exceeds limit");
       return new Release(tag,"Vyx Latest",new Asset(name,packageUri,size,""),new Asset(name+".sha256",checksumUri,side,""));
     }catch(com.intellij.openapi.progress.ProcessCanceledException cancelled){throw cancelled;}catch(Exception ex){last=ex;}
   }throw new IOException("No official Latest SDK asset for "+host()+" (retry or browse local compiler)",last);
 }
 private static List<Release> apiReleases(boolean latest,ProgressIndicator p)throws Exception{
   byte[] data=small(URI.create(API+(latest?"/latest":"?per_page=50")),4<<20,p);
   JsonElement json=JsonParser.parseString(new String(data,StandardCharsets.UTF_8));var list=new ArrayList<Release>();
   if(latest){Release r=release(json.getAsJsonObject(),host());if(r!=null)list.add(r);}
   else for(JsonElement e:json.getAsJsonArray()){check(p);try{Release r=release(e.getAsJsonObject(),host());if(r!=null)list.add(r);}catch(IOException|RuntimeException invalid){/* A historical release without verifiable assets is not offered. */}}
   return List.copyOf(list);
 }
 public static List<Release> releases(boolean latest,ProgressIndicator p)throws Exception{
   try{var list=apiReleases(latest,p);if(!latest||!list.isEmpty())return list;}
   catch(com.intellij.openapi.progress.ProcessCanceledException ex){throw ex;}
   catch(Exception ex){if(!latest)throw new IOException("Official release history API unavailable. Retry later or browse a local SDK. "+ex.getMessage(),ex);}
   return List.of(latestFallback(p));
 } static String digest(byte[] bytes)throws Exception{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));}
 static void verifyDigest(Asset a,String actual)throws IOException{if(!a.digest.equalsIgnoreCase("sha256:"+actual))throw new IOException("GitHub asset digest mismatch: "+a.name);}
 static String expectedChecksum(byte[] bytes,String filename)throws IOException{
   String line=new String(bytes,StandardCharsets.UTF_8).strip();var m=java.util.regex.Pattern.compile("(?i)^([a-f0-9]{64})(?:[ \t]+[ *]?([^\r\n]+))?$").matcher(line);
   if(!m.matches()||m.group(2)==null||!m.group(2).equals(filename))throw new IOException("Invalid official SHA-256 sidecar");return m.group(1).toLowerCase(Locale.ROOT);
 }
 static Path safe(Path root,String name)throws IOException{
   if(name.length()>2048||name.indexOf(0)>=0||name.contains("\\")||name.contains(":")||name.startsWith("/"))throw new IOException("Unsafe archive path");
   while(name.startsWith("./"))name=name.substring(2);
   if(name.equals(".")||name.isEmpty())return root;
   for(String part:name.split("/"))if(part.equals("..")||part.equals(".")||part.isEmpty()||part.endsWith(".")||part.endsWith(" ")||part.matches("(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\\..*)?"))throw new IOException("Unsafe path component");
   Path result=root.resolve(name).normalize();if(!result.startsWith(root)||result.equals(root))throw new IOException("Archive path traversal");return result;
 }
 private static long octal(byte[] b,int start,int n)throws IOException{String s=new String(b,start,n,StandardCharsets.US_ASCII).replace("\0","").strip();if(s.isEmpty())return 0;try{if(!s.matches("[0-7]+"))throw new NumberFormatException();return Long.parseLong(s,8);}catch(NumberFormatException ex){throw new IOException("Invalid tar number");}}
 private static String str(byte[] b,int start,int n){int end=start;while(end<start+n&&b[end]!=0)end++;return new String(b,start,end-start,StandardCharsets.UTF_8);}
 static void copy(InputStream in,OutputStream out,long size,ProgressIndicator p)throws IOException{byte[] buf=new byte[64*1024];while(size>0){check(p);int n=in.read(buf,0,(int)Math.min(size,buf.length));if(n<0)throw new EOFException("Truncated archive");out.write(buf,0,n);size-=n;}}
 static void chmod(Path path,long mode)throws IOException{if(!Files.getFileStore(path).supportsFileAttributeView("posix"))return;var perm=EnumSet.noneOf(PosixFilePermission.class);var bits=PosixFilePermission.values();for(int i=0;i<9;i++)if((mode&(1<<(8-i)))!=0)perm.add(bits[i]);Files.setPosixFilePermissions(path,perm);}
 private static String archiveKey(String value){return java.text.Normalizer.normalize(value,java.text.Normalizer.Form.NFC).toLowerCase(Locale.ROOT);}
 static void recordPath(Path root,Path path,Set<String> seen,Map<String,String> aliases)throws IOException{
   Path relative=root.relativize(path);String value=relative.toString().replace(java.io.File.separatorChar,'/');
   String key=archiveKey(value);if(!seen.add(key))throw new IOException("Duplicate/case-aliased archive path: "+value);
   for(Path parent=relative;parent!=null;parent=parent.getParent()){String raw=parent.toString().replace(java.io.File.separatorChar,'/');String folded=archiveKey(raw);String former=aliases.putIfAbsent(folded,raw);if(former!=null&&!former.equals(raw))throw new IOException("Case-aliased archive parent: "+raw);}
 }
 static void tar(Path archive,Path root,ProgressIndicator p)throws IOException{
   long total=0;int entries=0;Set<String> seen=new HashSet<>();Map<String,String> aliases=new HashMap<>();String longName=null;
   try(var in=new GZIPInputStream(Files.newInputStream(archive))){while(true){check(p);byte[] h=in.readNBytes(512);if(h.length!=512)throw new EOFException("Truncated tar header");boolean zero=true;for(byte b:h)if(b!=0){zero=false;break;}if(zero){byte[] end=in.readNBytes(512);if(end.length!=512||!Arrays.equals(end,new byte[512]))throw new IOException("Invalid tar end");return;}
      long sum=0;for(int i=0;i<512;i++)sum+=i>=148&&i<156?32:Byte.toUnsignedInt(h[i]);if(sum!=octal(h,148,8))throw new IOException("Invalid tar checksum");
      if(++entries>ENTRY_LIMIT)throw new IOException("Too many archive entries");long size=octal(h,124,12);if(size<0||size>EXTRACT_LIMIT||total>EXTRACT_LIMIT-size)throw new IOException("Archive too large");total+=size;
      char type=(char)h[156];String name=str(h,0,100);String prefix=str(h,345,155);if(h[262]==0&&!prefix.isBlank())name=prefix+"/"+name;
      if(type=='x'){if(size>16384||longName!=null)throw new IOException("Invalid PAX header");byte[] pax=in.readNBytes((int)size);int offset=0;while(offset<pax.length){int space=offset;while(space<pax.length&&pax[space]!=32)space++;if(space==pax.length)throw new IOException("Malformed PAX header");int len;try{len=Integer.parseInt(new String(pax,offset,space-offset,StandardCharsets.US_ASCII));}catch(NumberFormatException ex){throw new IOException("Malformed PAX length");}if(len<=space-offset+1||offset+len>pax.length||pax[offset+len-1]!=10)throw new IOException("Malformed PAX record");String record=new String(pax,space+1,offset+len-space-2,StandardCharsets.UTF_8);int eq=record.indexOf('=');if(eq<=0)throw new IOException("Malformed PAX value");String key=record.substring(0,eq);if(key.equals("path")){if(longName!=null)throw new IOException("Duplicate PAX path");longName=record.substring(eq+1);}else if(!Set.of("mtime","atime","ctime","uid","gid","uname","gname","SCHILY.fflags").contains(key))throw new IOException("Unsupported PAX attribute: "+key);offset+=len;}}
      else if(type=='L'){if(size>2048||longName!=null)throw new IOException("Invalid GNU tar name");longName=new String(in.readNBytes((int)size),StandardCharsets.UTF_8).replace("\0","");}
      else{if(longName!=null){name=longName;longName=null;}if(type!='0'&&type!=0&&type!='5')throw new IOException("Archive contains unsupported link or special file: "+name);
        if(type=='5'&&name.endsWith("/"))name=name.substring(0,name.length()-1);Path target=safe(root,name);recordPath(root,target,seen,aliases);
        if(type=='5'){if(size!=0)throw new IOException("Invalid directory size");Files.createDirectories(target);}
        else{if(target.equals(root))throw new IOException("Invalid archive root file");Files.createDirectories(target.getParent());try(var out=Files.newOutputStream(target,StandardOpenOption.CREATE_NEW)){copy(in,out,size,p);}chmod(target,octal(h,100,8)&0777);}
      }
      long padding=(512-size%512)%512;if(in.readNBytes((int)padding).length!=padding)throw new EOFException("Truncated tar padding");
   }}
 }
 static void zip(Path archive,Path root,ProgressIndicator p)throws IOException{
   // ZIP metadata must be inspected centrally before extracting: reject symlink/device entries.
   try(RandomAccessFile f=new RandomAccessFile(archive.toFile(),"r")){
     long length=f.length();int tail=(int)Math.min(length,65557L);byte[] bytes=new byte[tail];f.seek(length-tail);f.readFully(bytes);ByteBuffer b=ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);int e=-1;
     for(int i=tail-22;i>=0;i--)if(b.getInt(i)==0x06054b50&&i+22+Short.toUnsignedInt(b.getShort(i+20))==tail){e=i;break;}
     if(e<0||b.getShort(e+4)!=0||b.getShort(e+6)!=0)throw new IOException("Invalid or multi-disk ZIP");int count=Short.toUnsignedInt(b.getShort(e+10));long start=Integer.toUnsignedLong(b.getInt(e+16));if(count>ENTRY_LIMIT||start>=length)throw new IOException("Invalid ZIP central directory");
     f.seek(start);for(int i=0;i<count;i++){byte[] head=new byte[46];f.readFully(head);ByteBuffer h=ByteBuffer.wrap(head).order(ByteOrder.LITTLE_ENDIAN);if(h.getInt(0)!=0x02014b50)throw new IOException("Invalid ZIP entry");int mode=(h.getInt(38)>>>16)&0170000;if(mode!=0&&mode!=0100000&&mode!=0040000)throw new IOException("ZIP link or special file rejected");f.seek(f.getFilePointer()+Short.toUnsignedInt(h.getShort(28))+Short.toUnsignedInt(h.getShort(30))+Short.toUnsignedInt(h.getShort(32)));}
   }
   long total=0;Set<String> seen=new HashSet<>();Map<String,String> aliases=new HashMap<>();try(ZipFile zip=new ZipFile(archive.toFile())){var entries=zip.entries();while(entries.hasMoreElements()){check(p);var entry=entries.nextElement();String name=entry.getName();if(entry.isDirectory()&&name.endsWith("/"))name=name.substring(0,name.length()-1);Path path=safe(root,name);recordPath(root,path,seen,aliases);if(seen.size()>ENTRY_LIMIT)throw new IOException("Excess ZIP entries");long n=entry.getSize();if(n<0||n>EXTRACT_LIMIT||total>EXTRACT_LIMIT-n)throw new IOException("ZIP size limit");total+=n;if(entry.isDirectory())Files.createDirectories(path);else{if(path.equals(root))throw new IOException("Invalid root file");Files.createDirectories(path.getParent());try(var in=zip.getInputStream(entry);var out=Files.newOutputStream(path,StandardOpenOption.CREATE_NEW)){copy(in,out,n,p);if(in.read()!=-1)throw new IOException("ZIP size mismatch");}}}}
 }
 static void validateCpu(Path binary,String platform)throws IOException{
   boolean arm=platform.endsWith("arm64");if(!arm&&!platform.endsWith("x86_64"))throw new IOException("Unsupported SDK processor: "+platform);
   try(var f=new RandomAccessFile(binary.toFile(),"r")){
     byte[] header=new byte[64];if(f.length()<64)throw new IOException("SDK binary header too short");f.readFully(header);
     ByteBuffer b=ByteBuffer.wrap(header);
     if(platform.startsWith("windows")){if(header[0]!=77||header[1]!=90)throw new IOException("SDK is not PE");b.order(ByteOrder.LITTLE_ENDIAN);long offset=Integer.toUnsignedLong(b.getInt(60));if(offset>f.length()-6||offset<64)throw new IOException("Invalid PE header offset");f.seek(offset);byte[] pe=new byte[6];f.readFully(pe);ByteBuffer p=ByteBuffer.wrap(pe).order(ByteOrder.LITTLE_ENDIAN);if(p.getInt()!=0x00004550||Short.toUnsignedInt(p.getShort())!=(arm?0xaa64:0x8664))throw new IOException("PE SDK architecture mismatch");}
     else if(platform.startsWith("linux")){if(b.getInt()!=0x7f454c46||header[4]!=2||header[5]!=1&&header[5]!=2)throw new IOException("SDK is not 64-bit ELF");b.order(header[5]==1?ByteOrder.LITTLE_ENDIAN:ByteOrder.BIG_ENDIAN);if(Short.toUnsignedInt(b.getShort(18))!=(arm?183:62))throw new IOException("ELF SDK architecture mismatch");}
     else if(platform.startsWith("macos")){
       int magic=b.getInt();int expected=arm?0x0100000c:0x01000007;
       if(magic==0xfeedfacf||magic==0xcffaedfe){b.order(magic==0xcffaedfe?ByteOrder.LITTLE_ENDIAN:ByteOrder.BIG_ENDIAN);if(b.getInt(4)!=expected)throw new IOException("Mach-O SDK architecture mismatch");}
       else if(magic==0xcafebabe||magic==0xbebafeca||magic==0xcafebabf||magic==0xbfbafeca){boolean fat64=magic==0xcafebabf||magic==0xbfbafeca;ByteOrder order=magic==0xbebafeca||magic==0xbfbafeca?ByteOrder.LITTLE_ENDIAN:ByteOrder.BIG_ENDIAN;b.order(order);int count=b.getInt(4);if(count<1||count>64)throw new IOException("Invalid Mach-O fat architecture count");f.seek(8);boolean found=false;
         for(int i=0;i<count;i++){byte[] entry=new byte[fat64?32:20];f.readFully(entry);ByteBuffer a=ByteBuffer.wrap(entry).order(order);int cpu=a.getInt();a.getInt();long offset=fat64?a.getLong():Integer.toUnsignedLong(a.getInt());long size=fat64?a.getLong():Integer.toUnsignedLong(a.getInt());if(offset<0||size<32||offset>f.length()-size)throw new IOException("Invalid Mach-O fat slice");if(cpu==expected){long save=f.getFilePointer();f.seek(offset);byte[] thin=new byte[8];f.readFully(thin);ByteBuffer t=ByteBuffer.wrap(thin);int m=t.getInt();if(m!=0xfeedfacf&&m!=0xcffaedfe)throw new IOException("Invalid Mach-O fat slice header");t.order(m==0xcffaedfe?ByteOrder.LITTLE_ENDIAN:ByteOrder.BIG_ENDIAN);if(t.getInt(4)!=expected)throw new IOException("Fat slice architecture mismatch");f.seek(save);found=true;}}
         if(!found)throw new IOException("Mach-O fat SDK missing target architecture");}
       else throw new IOException("SDK is not 64-bit Mach-O");
     }else throw new IOException("Unsupported SDK platform");
   }
 }
 public static Path install(Release r,Path base,ProgressIndicator p)throws Exception{return install(r,base,p,VyxSdkManager::fetch);}
 static Path install(Release r,Path base,ProgressIndicator p,Transport transport)throws Exception{
   if(r.archive.size<=0||r.archive.size>DOWNLOAD_LIMIT||r.checksum.size<1||r.checksum.size>4096)throw new IOException("Unexpected release asset size");
   byte[] side;try(var stream=transport.fetch(r.checksum.url,p)){side=stream.readNBytes(4097);}if(side.length!=r.checksum.size||side.length>4096)throw new IOException("Unexpected checksum size");if(!r.sidecarOnly())verifyDigest(r.checksum,digest(side));String expected=expectedChecksum(side,r.archive.name);
   Files.createDirectories(base);Path destination=base.resolve(r.tag.replaceAll("[^a-zA-Z0-9._-]","_")+"-"+host()+"-"+expected.substring(0,12)).normalize();if(Files.exists(destination,LinkOption.NOFOLLOW_LINKS))throw new IOException("SDK already installed: "+destination);
   Path lock=destination.resolveSibling(destination.getFileName()+".installing");Files.createFile(lock);
   Path staging=Files.createTempDirectory(base,".vyx-download-"),archive=staging.resolve("archive"),unpack=staging.resolve("sdk");Files.createDirectory(unpack);
   try{MessageDigest hash=MessageDigest.getInstance("SHA-256");long n=0;try(var in=transport.fetch(r.archive.url,p);var out=Files.newOutputStream(archive,StandardOpenOption.CREATE_NEW)){byte[] buf=new byte[65536];for(int k;(k=in.read(buf))!=-1;){check(p);n+=k;if(n>r.archive.size||n>DOWNLOAD_LIMIT)throw new IOException("Download exceeds declared size");hash.update(buf,0,k);out.write(buf,0,k);if(p!=null)p.setFraction((double)n/r.archive.size);}}
      String actual=HexFormat.of().formatHex(hash.digest());if(n!=r.archive.size||!actual.equals(expected))throw new IOException("SDK SHA-256 or size mismatch");if(!r.sidecarOnly())verifyDigest(r.archive,actual);
      if(p!=null)p.setText("Validating/extracting official SDK");if(r.archive.name.endsWith(".tar.gz"))tar(archive,unpack,p);else if(r.archive.name.endsWith(".zip"))zip(archive,unpack,p);else throw new IOException("Unsupported SDK archive");
      Path executable=unpack.resolve("bin/"+(host().startsWith("windows")?"vyxc.exe":"vyxc"));if(!Files.isRegularFile(executable)||!Files.isRegularFile(unpack.resolve("source-commit"))||!Files.isRegularFile(unpack.resolve("version.txt")))throw new IOException("Invalid official SDK layout");
      String commit=Files.readString(unpack.resolve("source-commit")).strip();if(r.tag.startsWith("build-")&&!r.tag.equals("build-"+commit))throw new IOException("SDK source commit does not match release tag");
      Path nativeCompiler=unpack.resolve("bin/"+(host().startsWith("windows")?"vyxc-native.exe":"vyxc-native"));if(!Files.isRegularFile(nativeCompiler))throw new IOException("Missing SDK native compiler");
      validateCpu(nativeCompiler,host());if(host().startsWith("windows"))validateCpu(executable,host());else {chmod(executable,0755);chmod(nativeCompiler,0755);Path jobs=unpack.resolve("bin/vyx-jobs");if(Files.isRegularFile(jobs))chmod(jobs,0755);}
      check(p);if(Files.exists(destination,LinkOption.NOFOLLOW_LINKS))throw new IOException("SDK destination already exists");Files.move(unpack,destination,StandardCopyOption.ATOMIC_MOVE);return destination.resolve(unpack.relativize(executable));
   }finally{try(var walk=Files.walk(staging)){for(Path path:walk.sorted(Comparator.reverseOrder()).toList())Files.deleteIfExists(path);}finally{Files.deleteIfExists(lock);}}
 }
}
