using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using Vyx.VisualStudio;

internal static class SdkInstallerTests {
 static int count;
 static void Check(bool value,string name){if(!value)throw new Exception("FAIL "+name);Console.WriteLine("PASS "+name);count++;}
 static void Reject(Action fn,string name){try{fn();}catch(Exception e){if(e is InvalidDataException||e is IOException||e is NotSupportedException||e is OperationCanceledException||e is System.Xml.XmlException){Check(true,name+": "+e.GetType().Name);return;}throw;}throw new Exception("Unexpected accept: "+name);}
 static string Stage(string root){var path=Path.Combine(root,".stage-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(path);return path;}
 static int Main(string[] args){
  try{
   string output=Path.GetFullPath(args[0]),fixture=File.ReadAllText(args[1]),sourceArchive=Path.GetFullPath(args[2]),malicious=Path.GetFullPath(args[3]);
   Directory.CreateDirectory(output);var token=CancellationToken.None;
   Check(VyxSdkInstaller.NativeAsset()=="vyxc-windows-x86_64.tar.gz","Windows x64 native CPU");
   Check(VyxSdkInstaller.SelectAsset("Linux","x64")=="vyxc-linux-x86_64.tar.gz"&&VyxSdkInstaller.SelectAsset("macOS","arm64")=="vyxc-macos-arm64.tar.gz"&&VyxSdkInstaller.SelectAsset("macOS","x64")=="vyxc-macos-x86_64.tar.gz","official platform mappings");
   Reject(()=>VyxSdkInstaller.SelectAsset("Windows","arm64"),"unsupported Windows arm64");
   Reject(()=>VyxSdkInstaller.SelectAsset("Linux","arm64"),"unsupported Linux arm64");
   var release=VyxSdkInstaller.ParseReleases(fixture,VyxSdkInstaller.NativeAsset()).Single();
   Check(release.Tag.StartsWith("build-")&&release.Archive.Size==29566403,"real public release fixture");
   Check(!VyxSdkInstaller.ParseReleases(fixture.Replace("https://github.com/vyx-lang/vyx/releases/download/","https://example.org/"),VyxSdkInstaller.NativeAsset()).Any(),"reject nonofficial release URL");
   Check(!VyxSdkInstaller.ParseReleases(fixture.Replace("\"draft\": false","\"draft\": true"),VyxSdkInstaller.NativeAsset()).Any(),"reject draft");
   Check(!VyxSdkInstaller.ParseReleases(fixture.Replace("\"prerelease\": false","\"prerelease\": true"),VyxSdkInstaller.NativeAsset()).Any(),"reject prerelease");
   Check(VyxSdkInstaller.ParseLatestRedirect(new Uri("https://github.com/vyx-lang/vyx/releases/tag/"+release.Tag))==release.Tag,"latest redirect exact tag");
   Reject(()=>VyxSdkInstaller.ParseLatestRedirect(new Uri("https://github.com/evil/vyx/releases/tag/"+release.Tag)),"latest redirect wrong repo");
   Reject(()=>VyxSdkInstaller.ParseLatestRedirect(new Uri("https://example.org/vyx-lang/vyx/releases/tag/"+release.Tag)),"latest redirect wrong host");
   var sidecar=Encoding.ASCII.GetBytes(release.Archive.Digest+"  "+release.Archive.Name+"\n");
   var digest=VyxSdkInstaller.VerifySidecar(release,sidecar);Check(digest==release.Archive.Digest&&sidecar.LongLength==release.Checksum.Size,"published checksum sidecar bytes/digest");
   var bad=(byte[])sidecar.Clone();bad[0]=(byte)(bad[0]=='0'?'1':'0');
   Reject(()=>VyxSdkInstaller.VerifySidecar(release,bad),"bad official checksum hash");
   Reject(()=>VyxSdkInstaller.VerifyArchive(sourceArchive,release,new string('0',64),token),"bad archive digest");
   Reject(()=>VyxSdkInstaller.VerifyArchive(sourceArchive,release,digest,new CancellationToken(true)),"cancel verification");
   foreach(var archive in Directory.EnumerateFiles(malicious,"*.tar.gz")){
    string folder=Path.Combine(output,"reject-"+Path.GetFileNameWithoutExtension(archive));Directory.CreateDirectory(folder);
    Reject(()=>VyxSdkInstaller.ExtractTar(archive,folder,token),"archive "+Path.GetFileName(archive));
   }
   Reject(()=>VyxSdkInstaller.RequireX64Pe(Path.Combine(malicious,"arm64.exe")),"wrong PE architecture");
   var staging=Stage(output);File.Copy(sourceArchive,Path.Combine(staging,"verified.tar.gz"));
   string installed;
   using(var download=new VyxSdkInstaller.Download{Root=output,Stage=staging,Archive=Path.Combine(staging,"verified.tar.gz"),Release=release,Digest=digest}){
    installed=VyxSdkInstaller.InstallVerified(download,token);
    VyxSdkInstaller.RequireX64Pe(installed);
    Check(File.Exists(installed)&&File.Exists(Path.Combine(Path.GetDirectoryName(installed),"vyxc-native.exe")),"official archive extracted and committed without executing");
   }
   Check(!Directory.Exists(staging)&&File.Exists(installed),"staging cleanup keeps final SDK");
   string prefs=Path.Combine(output,"isolated-config");
   VyxSdkInstaller.SaveSelected(prefs,installed);
   Check(VyxSdkInstaller.ReadSelected(prefs)==installed,"selected compiler persists in isolated MSBuild property sheet");
   VyxSdkInstaller.SaveSelected(prefs,"");Check(VyxSdkInstaller.ReadSelected(prefs)=="","clear selection without deleting SDK");
   using(var marker=File.OpenRead(installed)){Check(marker.Length>0,"existing SDK stays untouched");}
   if(args.Length>4&&args[4]=="online"){
    try{
     using(var cts=new CancellationTokenSource(TimeSpan.FromMinutes(5))){
      var latest=VyxSdkInstaller.FetchAsync(true,cts.Token).GetAwaiter().GetResult().Single();
      Console.WriteLine("LIVE Latest: "+latest.Title+" "+latest.Archive.Name+" "+latest.Archive.Size+" bytes, API digest="+(latest.Archive.Digest??"unavailable; official sidecar"));
      using(var download=VyxSdkInstaller.DownloadAsync(latest,output,null,cts.Token).GetAwaiter().GetResult()){
       string live=VyxSdkInstaller.InstallVerified(download,cts.Token);
       Check(File.Exists(live)&&File.Exists(installed)&&live!=installed,"real official anonymous download/verify/atomic non-overwriting installation");
      }
     }
    }catch(Exception ex){Console.WriteLine("LIVE BLOCKED: "+ex);return 2;}
   }
   Console.WriteLine("SDK INSTALLER PASS "+count+" checks");return 0;
  }catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
 }
}
