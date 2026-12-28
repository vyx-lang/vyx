package org.vyxlang.jetbrains;
import com.intellij.execution.ExecutionException;
import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.openapi.project.Project;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import com.intellij.ide.impl.TrustedProjects;

public final class VyxCommands {
 private static final boolean WINDOWS=System.getProperty("os.name","").toLowerCase(Locale.ROOT).contains("win");
 private static final String EXE=WINDOWS?"vyxc.exe":"vyxc";
 private VyxCommands(){}
 private static Path candidate(String path){
   if(path==null||path.isBlank())return null;
   try{Path p=Path.of(path);return p.isAbsolute()&&Files.isRegularFile(p)&&(WINDOWS||Files.isExecutable(p))?p.normalize():null;}
   catch(InvalidPathException e){return null;}
 }
 public static Path resolveCompiler(String configured, Map<String,String> env) throws ExecutionException {
   if(configured!=null&&!configured.isBlank()){
     Path p=candidate(configured);if(p==null)throw new ExecutionException("Vyx compiler path is not an executable absolute file. Set it in Settings > Vyx: "+configured);return p;
   }
   String explicit=env.get("VYX_COMPILER");if(explicit!=null&&!explicit.isBlank()){
     Path p=candidate(explicit);if(p==null)throw new ExecutionException("VYX_COMPILER does not identify an executable absolute file.");return p;}
   String home=env.get("VYX_HOME");
   if(home!=null&&!home.isBlank()){try{Path p=candidate(Path.of(home,"bin",EXE).toString());if(p!=null)return p;}catch(InvalidPathException ignored){}}
   String path=env.getOrDefault("PATH","");
   for(String segment:path.split(java.util.regex.Pattern.quote(File.pathSeparator))){if(segment.isBlank())continue;
     try{Path p=candidate(Path.of(segment,EXE).toString());if(p!=null)return p;}catch(InvalidPathException ignored){}
   }
   throw new ExecutionException("vyxc not found. Install Vyx 0.4.71 or later and set Settings > Vyx > Compiler executable (or VYX_HOME/PATH).");
 }
 public static Path resolveManifest(Path start,Path bound) throws ExecutionException {
   Path dir=start.toAbsolutePath().normalize();
   if(!Files.isDirectory(dir))dir=dir.getParent();
   Path root=bound.toAbsolutePath().normalize();
   while(dir!=null&&dir.startsWith(root)){
     Path p=dir.resolve("Vyx.toml");if(Files.isRegularFile(p))return p;
     if(dir.equals(root))break;dir=dir.getParent();
   }
   throw new ExecutionException("No Vyx.toml found in this project or selected source ancestors.");
 }
 public static Path projectRoot(Project p) throws ExecutionException{
   String root=p.getBasePath();if(root==null)throw new ExecutionException("Open a local Vyx project first.");
   return Path.of(root).toAbsolutePath().normalize();
 }
 public static GeneralCommandLine command(Project p,List<String> args,Path cwd) throws ExecutionException {
   return command(p,args,cwd,"",Map.of());
 }
 public static GeneralCommandLine command(Project p,List<String> args,Path cwd,String configured,Map<String,String> extra) throws ExecutionException {
   if(!TrustedProjects.isTrusted(p))throw new ExecutionException("Vyx commands are disabled for untrusted projects.");
   var environment=new HashMap<>(System.getenv());environment.putAll(extra);
   Path compiler=resolveCompiler(configured.isBlank()?VyxSettings.get(p).getState().compilerPath:configured,environment);
   var cmd=commandLine(compiler,args,cwd,environment);
   if(!hasEnvironment(environment,"VYX_CMAKE")&&!args.isEmpty()&&List.of("run","build","check","test").contains(args.get(0))){
     Path bundled=Path.of(com.intellij.openapi.application.PathManager.getHomePath(),"plugins","cmake","bin","cmake");
     if(Files.isDirectory(bundled))try(var files=Files.walk(bundled,5)){
       String host=System.getProperty("os.arch","").toLowerCase(Locale.ROOT);
       String arch=host.contains("aarch64")||host.contains("arm64")?"aarch64":"x64";
       String bin=WINDOWS?"cmake.exe":"cmake";
       var selected=files.filter(f->f.getFileName().toString().equals(bin)&&Files.isRegularFile(f)).filter(f->f.toString().contains(arch)||f.toString().contains("arm64")&&arch.equals("aarch64")).findFirst();
       selected.ifPresent(f->cmd.withEnvironment("VYX_CMAKE",f.toString()));
     }catch(java.io.IOException ignored){}
   }
   cmd.withEnvironment(extra);
   if(!args.isEmpty()&&args.get(0).equals("dap")&&!hasEnvironment(extra,"VYX_LLDB_PYTHON_HOME")){
     String home=VyxSettings.get(p).getState().debuggerPythonHome;
     if(home!=null&&!home.isBlank())cmd.withEnvironment("VYX_LLDB_PYTHON_HOME",home.trim());
   }
   return cmd;
 }
 // For installed Windows SDKs, avoid the _wspawnv wrapper for protocol
 // processes. The IDE must own the actual server process and its cleanup.
 public static GeneralCommandLine commandLine(Path compiler,List<String> args,Path cwd,Map<String,String> parent) {
   Path executable=compiler;var additions=new HashMap<String,String>();
   if(WINDOWS&&compiler.getFileName().toString().equalsIgnoreCase("vyxc.exe")&&!args.isEmpty()&&List.of("lsp","dap").contains(args.get(0))){
     Path bin=compiler.getParent(),root=bin.getParent();
     var paths=Map.of("VYX_RUNTIME","lib/vyx_runtime.a","VYX_STDLIB","stdlib",
         "VYX_MLIR_LIBRARY","bin/vyx_mlir.dll","VYX_PROJECT","cmake/project/build.cmake","VYX_WEB","runtime/web/build.cmake");
     Path nativeExe=bin.resolve("vyxc-native.exe");
     if(Files.isRegularFile(nativeExe)&&Files.isRegularFile(root.resolve("source-commit"))
        &&Files.isRegularFile(root.resolve("version.txt"))&&paths.values().stream().allMatch(x->Files.exists(root.resolve(x)))){
       executable=nativeExe;
       paths.forEach((key,value)->{if(!hasEnvironment(parent,key))additions.put(key,root.resolve(value).toString());});
       var tools=Map.of("VYX_CLANG","clang.exe","VYX_MLIR_OPT","mlir-opt.exe","VYX_MLIR_TRANSLATE","mlir-translate.exe",
         "VYX_LLI","lli.exe","VYX_AR","llvm-ar.exe","VYX_WASM_LD","wasm-ld.exe","VYX_CMAKE","cmake.exe");
       tools.forEach((key,value)->{if(!hasEnvironment(parent,key))additions.put(key,value);});
     }
   }
   if(WINDOWS&&!args.isEmpty()&&args.get(0).equals("dap")&&!args.contains("--adapter")&&!hasEnvironment(parent,"VYX_LLDB_DAP")){
     int backend=args.indexOf("--debugger");
     if(backend<0||backend+1<args.size()&&args.get(backend+1).equals("lldb")){
       Path chosen=privateLldbDap(compiler);
       if(chosen==null)try{chosen=ideLldbDap(Path.of(com.intellij.openapi.application.PathManager.getHomePath()));}catch(RuntimeException ignored){}
       if(chosen!=null)additions.put("VYX_LLDB_DAP",chosen.toString());
     }
   }
   return new GeneralCommandLine(executable.toString()).withParameters(args).withCharset(StandardCharsets.UTF_8)
       .withEnvironment(additions).withWorkDirectory(cwd.toFile());
 }
 // Opt a visible ANSI-decoding console into color, never a protocol/capture pipe.
 static GeneralCommandLine coloredConsole(GeneralCommandLine command){
   Map<String,String> parent=new HashMap<>(System.getenv());parent.putAll(command.getEnvironment());
   var args=command.getParametersList().getList();
   if(!args.isEmpty()&&List.of("build","run","check","test").contains(args.get(0))
       &&!hasEnvironment(parent,"NO_COLOR")&&!hasEnvironment(parent,"VYX_COLOR"))command.withEnvironment("VYX_COLOR","always");
   // Visible build consoles opt into the single human target summary. The
   // environment hint is ignored by older SDKs; protocol/capture and receipt
   // callers do not enter this method.
   if(!args.isEmpty()&&args.get(0).equals("build")&&!hasEnvironment(parent,"VYX_BUILD_OUTPUT"))command.withEnvironment("VYX_BUILD_OUTPUT","summary");
   return command;
 }
 static Path privateLldbDap(Path compiler){
   Path bin=compiler.getParent(),root=bin==null?null:bin.getParent();if(root==null)return null;
   Path adapter=root.resolve("tools/debugger/lldb/bin/lldb-dap.exe");
   return Files.isRegularFile(adapter)?adapter.normalize():null;
 }
 static Path ideLldbDap(Path ideHome){
   String host=System.getProperty("os.arch","").toLowerCase(Locale.ROOT);
   String arch=host.contains("arm64")||host.contains("aarch64")?"arm64":"x64";
   for(String relative:List.of("bin/lldb/win/"+arch+"/bin/lldb-dap.exe","bin/lldb/bin/lldb-dap.exe","bin/lldb-dap.exe")){
     Path adapter=ideHome.resolve(relative);if(Files.isRegularFile(adapter))return adapter.normalize();
   }
   // CLion's LLDBFrontend.exe is not a standard DAP adapter. Never use it.
   return null;
 }
 private static boolean hasEnvironment(Map<String,String> environment,String key){
   return environment.entrySet().stream().anyMatch(e->e.getKey().equalsIgnoreCase(key)&&e.getValue()!=null&&!e.getValue().isEmpty());
 }
 public static GeneralCommandLine projectCommand(Project p,String verb,Path selected,boolean debug) throws ExecutionException {
   Path root=projectRoot(p);Path manifest=resolveManifest(selected==null?root:selected,root);
   var args=new ArrayList<String>(List.of(verb,"--manifest",manifest.toString()));
   int jobs=VyxSettings.get(p).getState().jobs;args.addAll(List.of("-j",Integer.toString(Math.max(1,Math.min(64,jobs)))));
   if(debug)args.add("-g");
   return command(p,args,manifest.getParent());
 }
 public static List<String> dapArguments(String debugger,String adapter,boolean probe) throws ExecutionException {
   if(!List.of("lldb","gdb").contains(debugger))throw new ExecutionException("Unsupported DAP debugger: "+debugger);
   var args=new ArrayList<String>(List.of("dap","--debugger",debugger));
   if(probe)args.add("--probe");
   if(adapter!=null&&!adapter.isBlank()){
     Path path=candidate(adapter);if(path==null)throw new ExecutionException("DAP adapter must be an executable absolute file.");
     args.addAll(List.of("--adapter",path.toString()));
   }
   return List.copyOf(args);
 }
 public static GeneralCommandLine dapCommand(Project p,boolean probe,Path cwd) throws ExecutionException {
   var s=VyxSettings.get(p).getState();
   return command(p,dapArguments(s.debugger,s.adapterPath,probe),cwd);
 }
 public static GeneralCommandLine dapProbe(Project p) throws ExecutionException {return dapCommand(p,true,projectRoot(p));}

}
