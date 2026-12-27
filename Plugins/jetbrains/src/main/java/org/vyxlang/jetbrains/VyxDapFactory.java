package org.vyxlang.jetbrains;

import com.intellij.execution.ExecutionException;
import com.intellij.execution.configurations.*;
import com.intellij.execution.process.ProcessHandler;
import com.intellij.execution.runners.ExecutionEnvironment;
import com.intellij.openapi.fileTypes.FileType;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.redhat.devtools.lsp4ij.dap.*;
import com.redhat.devtools.lsp4ij.dap.descriptors.*;
import com.redhat.devtools.lsp4ij.dap.definitions.DebugAdapterServerDefinition;
import com.redhat.devtools.lsp4ij.dap.configurations.DAPRunConfigurationOptions;
import org.jetbrains.annotations.NotNull;
import java.nio.file.Path;
import java.util.List;

/** Optional LSP4IJ adapter; the debugger and protocol implementation are real native processes. */
public final class VyxDapFactory extends DebugAdapterDescriptorFactory {
 private static final String LAUNCH = """
     {"request":"launch","type":"vyx","program":"@{file}","cwd":"@{workspaceFolder}","args":[],"stopOnEntry":false}
     """.replace("@{","$"+ "{");
 private static final String GDB_LAUNCH = """
     {"request":"launch","type":"vyx","program":"@{file}","cwd":"@{workspaceFolder}","args":[],"stopAtBeginningOfMainSubprogram":true}
     """.replace("@{","$"+ "{");
 private static final String ATTACH = """
     {"request":"attach","type":"vyx","program":"@{file}","pid":0,"stopOnEntry":true}
     """.replace("@{","$"+ "{");
 @Override public List<LaunchConfiguration> getLaunchConfigurations(){
   return List.of(new LaunchConfiguration("vyx-lldb-launch","Vyx LLDB: Launch executable",LAUNCH,DebugMode.LAUNCH),
      new LaunchConfiguration("vyx-gdb-launch","Vyx GDB: Launch executable",GDB_LAUNCH,DebugMode.LAUNCH),
      new LaunchConfiguration("vyx-native-attach","Vyx Native: Attach (set PID)",ATTACH,DebugMode.ATTACH));
 }
 @Override public boolean isDebuggableFile(@NotNull VirtualFile file,@NotNull Project p){return file.isInLocalFileSystem()&&"vyx".equals(file.getExtension());}
 @Override public boolean prepareConfiguration(@NotNull RunConfiguration config,@NotNull VirtualFile file,@NotNull Project p){
   return false; // A source document cannot be launched as a native executable; explicit binary selection is required.
 }
 @Override public DebugAdapterDescriptor createDebugAdapterDescriptor(@NotNull RunConfigurationOptions options,@NotNull ExecutionEnvironment env){
   return new Descriptor(options,env,getServerDefinition());
 }
 private static final class Descriptor extends DefaultDebugAdapterDescriptor {
   Descriptor(RunConfigurationOptions options,ExecutionEnvironment env,DebugAdapterServerDefinition def){super(options,env,def);}
   @Override public ProcessHandler startServer() throws ExecutionException{
     var p=environment.getProject();Path cwd=VyxCommands.projectRoot(p);
     if(options instanceof DAPRunConfigurationOptions cfg){
       String work=cfg.getResolvedWorkingDirectory(p);
       if(work!=null&&!work.isBlank())cwd=Path.of(work);
     }
     if(environment.getRunProfile() instanceof com.redhat.devtools.lsp4ij.dap.configurations.DAPRunConfiguration config){
       var extra=config.resolveEnvData().getEnvs();
       var settings=VyxSettings.get(p).getState();
       return startServer(VyxCommands.command(p,VyxCommands.dapArguments(settings.debugger,settings.adapterPath,false),cwd,extra.getOrDefault("VYX_COMPILER",""),extra));
     }
     return startServer(VyxCommands.dapCommand(p,false,cwd));
   }
   @Override public boolean isServerStartedForAttach(){return true;}
   @Override public @NotNull ServerReadyConfig getServerReadyConfig(@NotNull DebugMode mode){return new ServerReadyConfig(0);}
   @Override public FileType getFileType(){return VyxFileType.INSTANCE;}
   @Override public boolean isDebuggableFile(@NotNull VirtualFile file,@NotNull Project p){return file.isInLocalFileSystem()&&"vyx".equals(file.getExtension());}
 }
}
