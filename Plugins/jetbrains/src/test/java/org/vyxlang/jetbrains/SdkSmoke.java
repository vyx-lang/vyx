package org.vyxlang.jetbrains;
import java.io.*;
import java.nio.file.*;
import java.net.URI;
import java.util.*;
import java.util.zip.*;
public class SdkSmoke {
 static void verify(boolean pass,String message){if(!pass)throw new AssertionError(message);}
 static void reject(RunnableWithException work,String what)throws Exception{try{work.run();throw new AssertionError("accepted "+what);}catch(IOException|IllegalArgumentException expected){System.out.println("REJECTED "+what);}}
 interface RunnableWithException {void run()throws Exception;}
 public static void main(String[] argv)throws Exception{
   Path root=Files.createTempDirectory(Path.of(argv[0]),"sdk-smoke-");
   Path file=Path.of(argv[1]);String known="0156b1bb73720b922faf9f5690319f890a01ce6572a7350701970850aac6d680";String name=file.getFileName().toString();
   byte[] side=(known+"  "+name+"\n").getBytes(java.nio.charset.StandardCharsets.UTF_8);
   verify(VyxSdkManager.digest(side).equals("003bd89fdfb07ebf301596ec09236d57cf7ae6323ab5864dbda6f37532475345"),"actual official sidecar digest");
   verify(VyxSdkManager.digest(Files.readAllBytes(file)).equals(known),"actual official GitHub archive digest");
   var archive=new VyxSdkManager.Asset(name,URI.create("https://github.com/vyx-lang/vyx/releases/download/fixture/"+name),Files.size(file),"sha256:"+known);
   var checksum=new VyxSdkManager.Asset(name+".sha256",URI.create(archive.url()+".sha256"),side.length,"sha256:"+VyxSdkManager.digest(side));
   verify(VyxSdkManager.latestTag(URI.create("https://github.com/vyx-lang/vyx/releases/tag/build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d")).equals("build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d"),"latest redirect");
   for(String bad:List.of("https://github.com/other/vyx/releases/tag/build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d","https://example.org/vyx-lang/vyx/releases/tag/build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d","https://github.com/vyx-lang/vyx/releases/tag/unknown"))reject(()->VyxSdkManager.latestTag(URI.create(bad)),"invalid Latest redirect "+bad);
   var metadata=new com.google.gson.JsonObject();metadata.addProperty("tag_name","build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d");metadata.addProperty("name","Vyx 0.4.71");metadata.addProperty("draft",false);var assets=new com.google.gson.JsonArray();
   for(String platform:List.of("windows-x86_64","linux-x86_64","macos-arm64","macos-x86_64"))for(String extension:List.of(".tar.gz",".tar.gz.sha256")){var a=new com.google.gson.JsonObject();String assetName="vyxc-"+platform+extension;a.addProperty("name",assetName);a.addProperty("browser_download_url","https://github.com/vyx-lang/vyx/releases/download/"+metadata.get("tag_name").getAsString()+"/"+assetName);a.addProperty("size",100);a.addProperty("digest","sha256:"+"a".repeat(64));assets.add(a);}metadata.add("assets",assets);
   for(String platform:List.of("windows-x86_64","linux-x86_64","macos-arm64","macos-x86_64"))verify(VyxSdkManager.release(metadata,platform).archive().name().equals("vyxc-"+platform+".tar.gz"),"host release selection "+platform);
   verify(VyxSdkManager.release(metadata,"windows-arm64")==null&&VyxSdkManager.release(metadata,"linux-arm64")==null,"unsupported hosts must not substitute another architecture");
   assets.get(0).getAsJsonObject().addProperty("browser_download_url","https://github.com/other/repo/releases/download/invalid/asset");reject(()->VyxSdkManager.release(metadata,"windows-x86_64"),"incorrect release URL");
   var release=new VyxSdkManager.Release("build-90d8b15b95cdad56c08bdb26034ab5b6a220b87d","Vyx 0.4.71",archive,checksum);
   VyxSdkManager.Transport local=(url,progress)->url.equals(archive.url())?Files.newInputStream(file):new ByteArrayInputStream(side);
   Path executable=VyxSdkManager.install(release,root,null,local);
   verify(Files.isRegularFile(executable)&&executable.getFileName().toString().equals("vyxc.exe"),"actual SDK installed");
   System.out.println("OFFICIAL ARCHIVE INSTALL PASS "+executable);
   reject(()->VyxSdkManager.install(release,root,null,local),"overwrite an installed SDK");
   reject(()->VyxSdkManager.verifyDigest(archive,"00".repeat(32)),"asset digest mismatch");
   reject(()->VyxSdkManager.expectedChecksum(side,"wrong.tar.gz"),"sidecar wrong filename");
   Path fixture=Path.of(argv[2]);for(Path bad:Files.list(fixture).toList()){Path dir=Files.createTempDirectory(root,"bad-");reject(()->{if(bad.getFileName().toString().endsWith(".zip"))VyxSdkManager.zip(bad,dir,null);else VyxSdkManager.tar(bad,dir,null);},bad.getFileName().toString());}
   for(String path:List.of("../outside","/absolute","C:/device","a/../../b","a\\b","a/NUL","a/COM1.txt"))reject(()->VyxSdkManager.safe(root,path),path);
   if(argv.length>3){Path linux=Path.of(argv[3]);verify(VyxSdkManager.digest(Files.readAllBytes(linux)).equals("849059c754859836065c2acf72f714696d60219a59438e61a57dca9e19fe8285"),"official Linux archive digest");Path dir=Files.createTempDirectory(root,"linux-");VyxSdkManager.tar(linux,dir,null);verify(Files.isRegularFile(dir.resolve("bin/vyxc"))&&Files.isRegularFile(dir.resolve("source-commit")),"Linux SDK layout");VyxSdkManager.validateCpu(dir.resolve("bin/vyxc-native"),"linux-x86_64");reject(()->VyxSdkManager.validateCpu(dir.resolve("bin/vyxc-native"),"linux-arm64"),"Linux wrong CPU");System.out.println("OFFICIAL LINUX ARCHIVE EXTRACT PASS "+dir);}
   VyxSdkManager.validateCpu(executable,"windows-x86_64");reject(()->VyxSdkManager.validateCpu(executable,"windows-arm64"),"Windows wrong CPU");
   for(String platform:List.of("macos-x86_64","macos-arm64")){Path header=root.resolve(platform);var b=java.nio.ByteBuffer.allocate(64).order(java.nio.ByteOrder.LITTLE_ENDIAN);b.putInt(0xfeedfacf);b.putInt(platform.endsWith("arm64")?0x0100000c:0x01000007);Files.write(header,b.array());VyxSdkManager.validateCpu(header,platform);reject(()->VyxSdkManager.validateCpu(header,platform.endsWith("arm64")?"macos-x86_64":"macos-arm64"),"Mach-O wrong CPU "+platform);}
   reject(()->VyxSdkManager.expectedChecksum(known.getBytes(java.nio.charset.StandardCharsets.US_ASCII),name),"sidecar missing explicit filename");
   System.out.println("SDK SECURITY PASS");
 }
}
