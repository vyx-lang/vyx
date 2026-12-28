using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Xml;
using System.Xml.Linq;

namespace Vyx.VisualStudio {
 internal sealed class SdkAsset {
  public string Name, Url, Digest; public long Size;
 }
 internal sealed class SdkRelease {
  public string Tag, Title; public SdkAsset Archive, Checksum;
  public override string ToString()=>Title+" ("+Tag+")";
 }
 internal static class VyxSdkInstaller {
  const string Repo="https://api.github.com/repos/vyx-lang/vyx/releases";
  const string DownloadRoot="https://github.com/vyx-lang/vyx/releases/download/";
  const long MaxArchive=512L*1024*1024, MaxExpanded=1024L*1024*1024;
  const int MaxEntries=12000;
  static readonly Regex SafeTag=new Regex(@"^[A-Za-z0-9._-]{1,120}$",RegexOptions.CultureInvariant);
  static readonly Regex DigestRegex=new Regex(@"^[0-9a-fA-F]{64}$",RegexOptions.CultureInvariant);
  static readonly HashSet<string> RedirectHosts=new HashSet<string>(StringComparer.OrdinalIgnoreCase){
   "api.github.com","github.com","release-assets.githubusercontent.com","objects.githubusercontent.com","github-releases.githubusercontent.com"
  };
  static readonly HttpClient Client=new HttpClient(new HttpClientHandler {AllowAutoRedirect=false,UseCookies=false,SslProtocols=System.Security.Authentication.SslProtocols.Tls12}){Timeout=TimeSpan.FromMinutes(5)};
  static VyxSdkInstaller(){Client.DefaultRequestHeaders.UserAgent.ParseAdd("Vyx-VisualStudio/0.4.73");}
  internal static string ConfigRoot=>Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Vyx","VisualStudio");
  internal static string SdkRoot=>Path.Combine(ConfigRoot,"SDKs");
  internal static string SelectAsset(string system,string arch){
   string abi=null;
   if(system=="Windows"&&arch=="x64")abi="windows-x86_64";
   if(system=="Linux"&&arch=="x64")abi="linux-x86_64";
   if(system=="macOS"&&arch=="x64")abi="macos-x86_64";
   if(system=="macOS"&&arch=="arm64")abi="macos-arm64";
   if(abi==null)throw new NotSupportedException("No official Vyx SDK asset for "+system+" "+arch+". Browse for a local compiler instead.");
   return "vyxc-"+abi+".tar.gz";
  }
  [StructLayout(LayoutKind.Sequential)]
  struct SystemInfo {public ushort Architecture,Reserved; public uint PageSize; public IntPtr MinAddress,MaxAddress,ActiveMask;public uint ProcessorCount,ProcessorType,AllocationGranularity;public ushort Level,Revision;}
  [DllImport("kernel32.dll")] static extern void GetNativeSystemInfo(out SystemInfo info);
  internal static string NativeAsset(){GetNativeSystemInfo(out var info);return SelectAsset("Windows",info.Architecture==9?"x64":info.Architecture==12?"arm64":"unsupported");}
  static object Get(Dictionary<string,object> d,string key){d.TryGetValue(key,out var value);return value;}
  static string Str(Dictionary<string,object> d,string key)=>Get(d,key) as string??"";
  static bool Bool(Dictionary<string,object> d,string key)=>Get(d,key) is bool b&&b;
  internal static SdkRelease[] ParseReleases(string json,string assetName){
   var serializer=new JavaScriptSerializer{MaxJsonLength=4*1024*1024,RecursionLimit=30};
   var obj=serializer.DeserializeObject(json);
   var list=obj as object[]??new[]{obj};
   var result=new List<SdkRelease>();
   foreach(var item in list.OfType<Dictionary<string,object>>()){
    if(Bool(item,"draft")||Bool(item,"prerelease"))continue;
    string tag=Str(item,"tag_name");if(!SafeTag.IsMatch(tag)||tag=="."||tag=="..")continue;
    var assets=(Get(item,"assets") as object[]??Array.Empty<object>()).OfType<Dictionary<string,object>>().ToArray();
    SdkAsset Find(string name,long max){
     var rows=assets.Where(x=>Str(x,"name")==name).ToArray();if(rows.Length!=1)return null;
     var row=rows[0];var url=Str(row,"browser_download_url");
     if(url!=DownloadRoot+tag+"/"+name)return null;
     long size;try{size=Convert.ToInt64(Get(row,"size"));}catch{return null;}
     if(size<=0||size>max)return null;
     var digest=Str(row,"digest");
     if(digest.Length!=0&&(!digest.StartsWith("sha256:",StringComparison.Ordinal)||!DigestRegex.IsMatch(digest.Substring(7))))return null;
     return new SdkAsset{Name=name,Url=url,Size=size,Digest=digest.Length==0?null:digest.Substring(7).ToLowerInvariant()};
    }
    var archive=Find(assetName,MaxArchive);var checksum=Find(assetName+".sha256",4096);
    if(archive!=null&&checksum!=null)result.Add(new SdkRelease{Tag=tag,Title=Str(item,"name"),Archive=archive,Checksum=checksum});
   }
   return result.ToArray();
  }
  static void CheckUri(Uri uri){
   if(uri==null||uri.Scheme!="https"||!uri.IsDefaultPort||!string.IsNullOrEmpty(uri.UserInfo)||!RedirectHosts.Contains(uri.Host))
    throw new InvalidDataException("GitHub download redirect is not an allowed HTTPS host.");
  }
  static async Task<HttpResponseMessage> OpenAsync(string url,CancellationToken token,HttpMethod method=null){
   Uri uri=new Uri(url);
   for(int count=0;count<=5;count++){
    CheckUri(uri);
    HttpResponseMessage response;
    using(var request=new HttpRequestMessage(method??HttpMethod.Get,uri))response=await Client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token).ConfigureAwait(false);
    int status=(int)response.StatusCode;
    if(status>=300&&status<400){
     var location=response.Headers.Location;response.Dispose();
     if(location==null)throw new InvalidDataException("Missing release redirect.");
     uri=location.IsAbsoluteUri?location:new Uri(uri,location);continue;
    }
    if(!response.IsSuccessStatusCode){response.Dispose();throw new IOException("Official GitHub returned HTTP "+status+". Retry or browse for a local SDK.");}
    return response;
   }
   throw new InvalidDataException("Too many GitHub redirects.");
  }
  static async Task<byte[]> ReadSmallAsync(string url,int limit,CancellationToken token){
   using(var res=await OpenAsync(url,token).ConfigureAwait(false))
   using(var stream=await res.Content.ReadAsStreamAsync().ConfigureAwait(false))
   using(var output=new MemoryStream()){
    if(res.Content.Headers.ContentLength>limit)throw new InvalidDataException("Release metadata is too large.");
    var b=new byte[8192];int n;
    while((n=await stream.ReadAsync(b,0,b.Length,token).ConfigureAwait(false))>0){
     if(output.Length+n>limit)throw new InvalidDataException("Release metadata is too large.");
     output.Write(b,0,n);
    }return output.ToArray();
   }
  }
  internal static string ParseLatestRedirect(Uri location){
   const string official="https://github.com/vyx-lang/vyx/releases/tag/";
   if(location==null)throw new InvalidDataException("Official Latest redirect is absent.");
   if(!location.IsAbsoluteUri)location=new Uri(new Uri("https://github.com"),location);
   CheckUri(location);
   if(!location.AbsoluteUri.StartsWith(official,StringComparison.Ordinal))throw new InvalidDataException("Unexpected GitHub Latest release redirect.");
   string tag=location.AbsoluteUri.Substring(official.Length);
   if(!SafeTag.IsMatch(tag)||tag=="."||tag=="..")throw new InvalidDataException("Invalid Latest release tag.");
   return tag;
  }
  static async Task<SdkRelease> FetchLatestFallbackAsync(string assetName,CancellationToken token){
   string tag;
   using(var request=new HttpRequestMessage(HttpMethod.Head,"https://github.com/vyx-lang/vyx/releases/latest"))
   using(var response=await Client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token).ConfigureAwait(false)){
    int status=(int)response.StatusCode;
    if(status<300||status>=400)throw new IOException("Official GitHub Latest redirect unavailable. Retry or browse a local SDK.");
    tag=ParseLatestRedirect(response.Headers.Location);
   }
   async Task<SdkAsset> Head(string name,long limit){
    string url=DownloadRoot+tag+"/"+name;
    using(var response=await OpenAsync(url,token,HttpMethod.Head).ConfigureAwait(false)){
     long? size=response.Content.Headers.ContentLength;
     if(size==null||size<=0||size>limit)throw new InvalidDataException("Official release asset size unavailable or too large.");
     return new SdkAsset{Name=name,Url=url,Size=size.Value,Digest=null};
    }
   }
   return new SdkRelease{Tag=tag,Title=tag+" (Latest; verified by official SHA-256 sidecar)",Archive=await Head(assetName,MaxArchive).ConfigureAwait(false),Checksum=await Head(assetName+".sha256",4096).ConfigureAwait(false)};
  }
  internal static async Task<SdkRelease[]> FetchAsync(bool latest,CancellationToken token){
   var assetName=NativeAsset();byte[] bytes;
   try{bytes=await ReadSmallAsync(Repo+(latest?"/latest":"?per_page=20"),4*1024*1024,token).ConfigureAwait(false);}
   catch(Exception ex) when(latest&&!token.IsCancellationRequested&&(ex is IOException||ex is HttpRequestException||ex is TaskCanceledException)){
    return new[]{await FetchLatestFallbackAsync(assetName,token).ConfigureAwait(false)};
   }
   var releases=ParseReleases(new UTF8Encoding(false,true).GetString(bytes),assetName);
   if(releases.Length==0)throw new IOException("No verified "+assetName+" and SHA-256 sidecar in the selected official releases. Browse or retry.");
   return releases;
  }
  static string Hex(byte[] b)=>BitConverter.ToString(b).Replace("-","").ToLowerInvariant();
  static string Sha(byte[] bytes){using(var h=SHA256.Create())return Hex(h.ComputeHash(bytes));}
  internal static string VerifySidecar(SdkRelease release,byte[] bytes){
   if(bytes.LongLength!=release.Checksum.Size||bytes.Length>4096)throw new InvalidDataException("Checksum file size mismatch.");
   if(release.Checksum.Digest!=null&&Sha(bytes)!=release.Checksum.Digest)throw new InvalidDataException("Published checksum-file SHA-256 mismatch.");
   var line=new UTF8Encoding(false,true).GetString(bytes).TrimEnd('\r','\n');
   var match=Regex.Match(line,@"^([a-fA-F0-9]{64})[ \t]+\*?([A-Za-z0-9._-]+)$",RegexOptions.CultureInvariant);
   if(!match.Success||match.Groups[2].Value!=release.Archive.Name)throw new InvalidDataException("Checksum does not name the exact selected archive.");
   var digest=match.Groups[1].Value.ToLowerInvariant();
   if(release.Archive.Digest!=null&&release.Archive.Digest!=digest)throw new InvalidDataException("GitHub API and checksum sidecar disagree.");
   return digest;
  }
  internal static string VerifyArchive(string archive,SdkRelease release,string digest,CancellationToken token){
   if(new FileInfo(archive).Length!=release.Archive.Size||release.Archive.Size>MaxArchive)throw new InvalidDataException("Release archive size mismatch.");
   using(var f=File.OpenRead(archive))using(var h=SHA256.Create()){
    var b=new byte[65536];int n;
    while((n=f.Read(b,0,b.Length))>0){token.ThrowIfCancellationRequested();h.TransformBlock(b,0,n,b,0);}
    h.TransformFinalBlock(Array.Empty<byte>(),0,0);var actual=Hex(h.Hash);
    if(actual!=digest)throw new InvalidDataException("Release archive SHA-256 mismatch.");
    return actual;
   }
  }
  static string OwnStage(string root){
   root=Path.GetFullPath(root);
   Directory.CreateDirectory(root);
   var stage=Path.Combine(root,".stage-"+Guid.NewGuid().ToString("N"));
   Directory.CreateDirectory(stage);return stage;
  }
  internal static void Cleanup(string root,string stage){
   root=Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar);
   stage=Path.GetFullPath(stage);
   if(!string.Equals(Path.GetDirectoryName(stage),root,StringComparison.OrdinalIgnoreCase)||
      !Regex.IsMatch(Path.GetFileName(stage),@"^\.stage-[a-f0-9]{32}$"))return;
   if(Directory.Exists(stage)&&(File.GetAttributes(stage)&FileAttributes.ReparsePoint)==0)Directory.Delete(stage,true);
  }
  internal sealed class Download : IDisposable {
   internal string Root,Stage,Archive,Digest; internal SdkRelease Release;
   public void Dispose(){if(Stage!=null)Cleanup(Root,Stage);Stage=null;}
  }
  internal static async Task<Download> DownloadAsync(SdkRelease release,string root,IProgress<string> progress,CancellationToken token){
   var work=new Download{Root=Path.GetFullPath(root),Release=release};
   try{
    token.ThrowIfCancellationRequested();work.Stage=OwnStage(work.Root);work.Archive=Path.Combine(work.Stage,"verified.tar.gz");
    progress?.Report("Downloading official SHA-256 checksum…");
    var sidecar=await ReadSmallAsync(release.Checksum.Url,4096,token).ConfigureAwait(false);
    work.Digest=VerifySidecar(release,sidecar);
    using(var res=await OpenAsync(release.Archive.Url,token).ConfigureAwait(false))
    using(var input=await res.Content.ReadAsStreamAsync().ConfigureAwait(false))
    using(var output=new FileStream(work.Archive,FileMode.CreateNew,FileAccess.Write,FileShare.None,65536,true)){
     if(res.Content.Headers.ContentLength.HasValue&&res.Content.Headers.ContentLength.Value!=release.Archive.Size)throw new InvalidDataException("Unexpected archive length.");
     var b=new byte[65536];long total=0;int n;
     while((n=await input.ReadAsync(b,0,b.Length,token).ConfigureAwait(false))>0){
      total+=n;if(total>release.Archive.Size||total>MaxArchive)throw new InvalidDataException("Archive exceeds published size.");
      await output.WriteAsync(b,0,n,token).ConfigureAwait(false);
      progress?.Report("Downloading "+(100*total/release.Archive.Size)+"%…");
     }
    }
    progress?.Report("Verifying SHA-256…");
    VerifyArchive(work.Archive,release,work.Digest,token);return work;
   }catch{work.Dispose();throw;}
  }
  static int ReadExact(Stream input,byte[] block,int count,CancellationToken token){
   int pos=0;while(pos<count){token.ThrowIfCancellationRequested();int n=input.Read(block,pos,count-pos);if(n<=0)break;pos+=n;}return pos;
  }
  static string TarText(byte[] b,int offset,int count){
   int end=offset;while(end<offset+count&&b[end]!=0)end++;
   for(int i=end;i<offset+count;i++)if(b[i]!=0)throw new InvalidDataException("Nonzero bytes after TAR field terminator.");
   return new UTF8Encoding(false,true).GetString(b,offset,end-offset);
  }
  static long TarNumber(byte[] b,int offset,int count){
   var s=Encoding.ASCII.GetString(b,offset,count).Trim('\0',' ');
   if(s.Length==0||s.Any(c=>c<'0'||c>'7'))throw new InvalidDataException("Invalid TAR octal field.");
   try{return Convert.ToInt64(s,8);}catch{throw new InvalidDataException("TAR number overflow.");}
  }
  static string SafePath(string root,string name,bool directory){
   if(name.StartsWith("./",StringComparison.Ordinal))name=name.Substring(2);
   if(directory)name=name.TrimEnd('/');
   if(directory&&(name=="."||name==""))return null;
   if(name.Length==0||name.Length>512||name.StartsWith("/")||name.Contains("\\")||name.Contains(":"))throw new InvalidDataException("Unsafe SDK archive path.");
   var components=name.Split('/');
   if(components.Length>32)throw new InvalidDataException("SDK archive path depth exceeded.");
   foreach(var component in components){
    if(component.Length==0||component.Length>100||component=="."||component==".."||component.EndsWith(".",StringComparison.Ordinal)||component.EndsWith(" ",StringComparison.Ordinal)||
       component.IndexOfAny(Path.GetInvalidFileNameChars())>=0||Regex.IsMatch(component,@"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)",RegexOptions.IgnoreCase))
     throw new InvalidDataException("Unsafe SDK archive path component.");
   }
   var dest=Path.GetFullPath(Path.Combine(root,Path.Combine(components)));
   if(!dest.StartsWith(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("SDK path escapes staging folder.");
   return dest;
  }
  internal static void ExtractTar(string archive,string root,CancellationToken token,IProgress<string> progress=null){
   root=Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar);Directory.CreateDirectory(root);
   if(Directory.EnumerateFileSystemEntries(root).Any())throw new InvalidDataException("Extraction directory must be empty.");
   if((File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException("Extraction directory is a reparse point.");
   var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);var aliases=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);long total=0;int entries=0,zeros=0;bool rootEntry=false;
   using(var f=File.OpenRead(archive))using(var gz=new GZipStream(f,CompressionMode.Decompress)){
    var header=new byte[512];var buf=new byte[65536];
    for(;;){
     if(ReadExact(gz,header,512,token)!=512)throw new InvalidDataException("Truncated TAR archive.");
     if(header.All(x=>x==0)){if(++zeros==2)break;continue;}if(zeros!=0)throw new InvalidDataException("Invalid TAR end marker.");
     if(++entries>MaxEntries)throw new InvalidDataException("SDK archive entry limit exceeded.");
     long sum=0;for(int i=0;i<512;i++)sum+=(i>=148&&i<156)?32:header[i];
     if(sum!=TarNumber(header,148,8))throw new InvalidDataException("Invalid TAR header checksum.");
     if(Encoding.ASCII.GetString(header,257,5)!="ustar")throw new InvalidDataException("Unsupported TAR format.");
     byte type=header[156];bool directory=type==(byte)'5';
     if(!directory&&type!=0&&type!=(byte)'0')throw new InvalidDataException("Archive links, extensions and special files are not permitted.");
     string name=TarText(header,0,100),prefix=TarText(header,345,155);
     if(prefix.Length>0)name=prefix+"/"+name;
     long size=TarNumber(header,124,12);
     if(size<0||size>MaxArchive||(directory&&size!=0)||total+size>MaxExpanded)throw new InvalidDataException("SDK expanded-size limit exceeded.");
     total+=size;
     string dest=SafePath(root,name,directory);
     if(dest==null){if(rootEntry)throw new InvalidDataException("Duplicate SDK root entry.");rootEntry=true;continue;}
     if(!seen.Add(dest))throw new InvalidDataException("Duplicate SDK archive path.");
     for(string ancestor=dest;!string.Equals(ancestor,root,StringComparison.OrdinalIgnoreCase);ancestor=Path.GetDirectoryName(ancestor)){
      string key=ancestor.Normalize(NormalizationForm.FormC);
      if(aliases.TryGetValue(key,out var prior)&&!string.Equals(prior,ancestor,StringComparison.Ordinal))throw new InvalidDataException("Case or Unicode alias in SDK archive path.");
      aliases[key]=ancestor;
     }
     if(directory)Directory.CreateDirectory(dest);
     else {
      Directory.CreateDirectory(Path.GetDirectoryName(dest));
      using(var output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
       long remaining=size;while(remaining>0){
        int amount=(int)Math.Min(buf.Length,remaining);
        if(ReadExact(gz,buf,amount,token)!=amount)throw new InvalidDataException("Truncated SDK archive entry.");
        output.Write(buf,0,amount);remaining-=amount;
       }
      }
      int pad=(int)((512-size%512)%512);
      if(pad>0&&(ReadExact(gz,buf,pad,token)!=pad||buf.Take(pad).Any(x=>x!=0)))throw new InvalidDataException("Invalid TAR file padding.");
     }
     if(entries%32==0)progress?.Report("Extracting verified SDK ("+entries+" files/directories)…");
    }
    int n;long tail=0;
    while((n=gz.Read(buf,0,buf.Length))>0){
     token.ThrowIfCancellationRequested();tail+=n;
     if(tail>1024*1024||buf.Take(n).Any(x=>x!=0))throw new InvalidDataException("Unexpected data after TAR end.");
    }
   }
  }
  internal static void RequireX64Pe(string path){
   using(var reader=new BinaryReader(File.OpenRead(path))){
    if(reader.BaseStream.Length<64||reader.ReadUInt16()!=0x5a4d)throw new InvalidDataException("SDK executable is not a Windows PE file.");
    reader.BaseStream.Position=0x3c;uint pe=reader.ReadUInt32();
    if(pe>reader.BaseStream.Length-6)throw new InvalidDataException("Invalid PE header.");
    reader.BaseStream.Position=pe;
    if(reader.ReadUInt32()!=0x00004550||reader.ReadUInt16()!=0x8664)throw new InvalidDataException("SDK executable is not Windows x64.");
   }
  }
  internal static string InstallVerified(Download download,CancellationToken token,IProgress<string> progress=null){
   token.ThrowIfCancellationRequested();
   VerifyArchive(download.Archive,download.Release,download.Digest,token);
   var unpacked=Path.Combine(download.Stage,"sdk");
   ExtractTar(download.Archive,unpacked,token,progress);
   var compiler=Path.Combine(unpacked,"bin","vyxc.exe");
   RequireX64Pe(compiler);RequireX64Pe(Path.Combine(unpacked,"bin","vyxc-native.exe"));
   if(!File.Exists(Path.Combine(unpacked,"lib","vyx_runtime.a"))||!File.Exists(Path.Combine(unpacked,"bin","vyx_mlir.dll"))||
      !Directory.Exists(Path.Combine(unpacked,"stdlib"))||!File.Exists(Path.Combine(unpacked,"cmake","project","build.cmake"))||!File.Exists(Path.Combine(unpacked,"source-commit"))||!File.Exists(Path.Combine(unpacked,"version.txt")))throw new InvalidDataException("Incomplete Vyx SDK layout.");
   string commit=File.ReadAllText(Path.Combine(unpacked,"source-commit")).Trim();
   if(download.Release.Tag.StartsWith("build-",StringComparison.Ordinal)&&download.Release.Tag!="build-"+commit)throw new InvalidDataException("SDK source commit differs from official release tag.");
   token.ThrowIfCancellationRequested();
   if(!SafeTag.IsMatch(download.Release.Tag)||download.Release.Tag=="."||download.Release.Tag=="..")throw new InvalidDataException("Invalid release tag.");
   var final=Path.Combine(download.Root,download.Release.Tag+"-"+download.Digest.Substring(0,12)+"-"+Guid.NewGuid().ToString("N").Substring(0,8));
   using(var receipt=new StreamWriter(new FileStream(Path.Combine(unpacked,"VyxSdkReceipt.txt"),FileMode.CreateNew,FileAccess.Write),new UTF8Encoding(false)))receipt.Write(download.Release.Tag+"\n"+download.Release.Archive.Name+"\n"+download.Digest+"\n");
   Directory.Move(unpacked,final);
   return Path.Combine(final,"bin","vyxc.exe");
  }
  internal static string ReadSelected(string root){
   var file=Path.Combine(root,"VyxCompiler.props");
   if(!File.Exists(file))return null;
   using(var reader=XmlReader.Create(file,new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null,MaxCharactersInDocument=8192})){
    var x=XDocument.Load(reader);
    var ns=(XNamespace)"http://schemas.microsoft.com/developer/msbuild/2003";
    return x.Root?.Element(ns+"PropertyGroup")?.Element(ns+"VyxInstalledCompiler")?.Value;
   }
  }
  internal static string ValidateSelected(string selected){
   if(string.IsNullOrWhiteSpace(selected))return "";
   selected=CompilerLocator.RequirePath(selected,"Compiler");
   if(selected.Contains("$(")||selected.Contains("@(")||selected.Contains("%")||selected.Contains("!")||selected.Contains("'"))throw new InvalidDataException("Compiler path contains MSBuild/shell expansion characters. Select a safe literal path.");
   return selected;
  }
  internal static void SaveSelected(string root,string selected){
   selected=ValidateSelected(selected);
   Directory.CreateDirectory(root);
   var ns=(XNamespace)"http://schemas.microsoft.com/developer/msbuild/2003";
   var doc=new XDocument(new XElement(ns+"Project",new XElement(ns+"PropertyGroup",new XElement(ns+"VyxInstalledCompiler",selected))));
   var file=Path.Combine(root,"VyxCompiler.props");var tmp=Path.Combine(root,"VyxCompiler."+Guid.NewGuid().ToString("N")+".tmp");
   try{
    using(var writer=XmlWriter.Create(tmp,new XmlWriterSettings{Encoding=new UTF8Encoding(false),Indent=true}))doc.Save(writer);
    if(File.Exists(file))File.Replace(tmp,file,null);else File.Move(tmp,file);
   }finally{if(File.Exists(tmp))File.Delete(tmp);}
  }
 }
}
