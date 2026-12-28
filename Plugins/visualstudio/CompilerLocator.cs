using System;
using System.IO;
namespace Vyx.VisualStudio {
 internal static class CompilerLocator {
  internal static string Find()=>Find(VyxSdkInstaller.ConfigRoot);
  internal static string Find(string root,bool ignoreManaged=false) {
   string managed=null;
   try { if(!ignoreManaged)managed=VyxSdkInstaller.ReadSelected(root); } catch(System.Xml.XmlException) {}
   if(!string.IsNullOrWhiteSpace(managed)) {
    try { return RequirePath(managed,"Tools > Options > Vyx > SDK"); } catch(FileNotFoundException) {}
   }
   string path=Environment.GetEnvironmentVariable("VYX_COMPILER");
   if(!string.IsNullOrWhiteSpace(path)&&(!ignoreManaged||!string.Equals(path,exportedPath,StringComparison.OrdinalIgnoreCase))) return RequirePath(path,"VYX_COMPILER");
   string home=Environment.GetEnvironmentVariable("VYX_HOME");
   if(!string.IsNullOrWhiteSpace(home)) return RequirePath(Path.Combine(home,"bin","vyxc.exe"),"VYX_HOME");
   foreach(var raw in (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator)) {
    var dir=raw.Trim().Trim('"');
    if(string.IsNullOrEmpty(dir)||!IsAbsolute(dir)) continue;
    try { var f=Path.Combine(dir,"vyxc.exe"); if(File.Exists(f)) return RequirePath(f,"PATH"); } catch(ArgumentException) {} catch(FileNotFoundException) {}
   }
   throw new FileNotFoundException("Vyx compiler not found. Open Tools > Options > Vyx > SDK to browse or download an official release.");
  }
  static string exportedPath;
  internal static void ExportProcessSelection(string path) {
   // Old Open Folder tasks read VYX_COMPILER. Export only into this VS process,
   // never machine/user environment or PATH; respect an explicit inherited value.
   var current=Environment.GetEnvironmentVariable("VYX_COMPILER");
   if(!string.IsNullOrWhiteSpace(current)&&!string.Equals(current,exportedPath,StringComparison.OrdinalIgnoreCase))return;
   string next=string.IsNullOrWhiteSpace(path)?null:RequirePath(path,"Compiler");
   Environment.SetEnvironmentVariable("VYX_COMPILER",next,EnvironmentVariableTarget.Process);exportedPath=next;
  }
  internal static void ConfigureProtocolServer(System.Diagnostics.ProcessStartInfo info) {
   var compiler=info.FileName;
   var folder=Path.GetDirectoryName(compiler);
   var parent=Directory.GetParent(folder);
   if(parent==null||!string.Equals(Path.GetFileName(folder),"bin",StringComparison.OrdinalIgnoreCase)||
      (!string.Equals(Path.GetFileName(compiler),"vyxc.exe",StringComparison.OrdinalIgnoreCase)&&
       !string.Equals(Path.GetFileName(compiler),"vyxc-native.exe",StringComparison.OrdinalIgnoreCase))) return;
   var root=parent.FullName;
   var native=Path.Combine(folder,"vyxc-native.exe");
   var runtime=Path.Combine(root,"lib","vyx_runtime.a");
   var standard=Path.Combine(root,"stdlib");
   var mlir=Path.Combine(folder,"vyx_mlir.dll");
   var project=Path.Combine(root,"cmake","project","build.cmake");
   var web=Path.Combine(root,"runtime","web","build.cmake");
   if(!File.Exists(native)||!File.Exists(runtime)||!Directory.Exists(standard)||!File.Exists(mlir)||!File.Exists(project)||!File.Exists(web))return;
   // The official Windows SDK wrapper waits in _wspawnv. Launch the native
   // image directly so the connection owns the process and its worker guard.
   info.FileName=native;
   SetDefault(info,"VYX_RUNTIME",runtime);
   SetDefault(info,"VYX_STDLIB",standard);
   SetDefault(info,"VYX_MLIR_LIBRARY",mlir);
   SetDefault(info,"VYX_PROJECT",project);
   SetDefault(info,"VYX_WEB",web);
   string[] names={"CLANG","MLIR_OPT","MLIR_TRANSLATE","LLI","AR","WASM_LD","CMAKE"};
   string[] binaries={"clang.exe","mlir-opt.exe","mlir-translate.exe","lli.exe","llvm-ar.exe","wasm-ld.exe","cmake.exe"};
   for(int i=0;i<names.Length;++i)SetDefault(info,"VYX_"+names[i],binaries[i]);
  }
  static void SetDefault(System.Diagnostics.ProcessStartInfo info,string key,string value) {
   if(string.IsNullOrEmpty(info.EnvironmentVariables[key]))info.EnvironmentVariables[key]=value;
  }
  static bool IsAbsolute(string path) {
   return (path.Length>=3&&char.IsLetter(path[0])&&path[1]==':'&&(path[2]=='/'||path[2]=='\\'))||
          (path.Length>2&&path[0]=='\\'&&path[1]=='\\');
  }
  internal static string RequirePath(string path,string key) {
   path=path.Trim().Trim('"');
   if(!IsAbsolute(path)||!File.Exists(path)||!string.Equals(Path.GetExtension(path),".exe",StringComparison.OrdinalIgnoreCase))
    throw new FileNotFoundException(key+" must resolve to an existing absolute executable path: "+path);
   try { VyxSdkInstaller.RequireX64Pe(path); } catch(Exception ex) when(ex is InvalidDataException||ex is IOException) { throw new FileNotFoundException(key+" must be a Windows x64 executable.",ex); }
   return Path.GetFullPath(path);
  }
 }
}
