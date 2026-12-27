package org.vyxlang.jetbrains;
import com.intellij.execution.*;
import com.intellij.execution.configurations.*;
import com.intellij.execution.runners.*;
import com.intellij.execution.executors.DefaultDebugExecutor;
import com.intellij.openapi.progress.*;
import com.intellij.openapi.ui.Messages;
import com.intellij.openapi.fileEditor.FileDocumentManager;
import com.redhat.devtools.lsp4ij.dap.*;
import com.redhat.devtools.lsp4ij.dap.configurations.DAPRunConfiguration;
import com.google.gson.*;
import java.nio.file.Path;
import org.jetbrains.annotations.NotNull;

/** Debug executor delegates to the installed LSP4IJ xdebugger client after a real -g build. */
public final class VyxDebugRunner implements ProgramRunner<RunnerSettings> {
 @Override public String getRunnerId(){return "VyxNativeDAP";}
 @Override public boolean canRun(String executor,RunProfile profile){return DefaultDebugExecutor.EXECUTOR_ID.equals(executor)&&profile instanceof VyxRunType.Config c&&c.mode.equals("run");}
 public static DAPRunConfiguration createDAP(VyxRunType.Config c,Path executable)throws ExecutionException {
   var p=c.getProject();
   var def=DebugAdapterManager.getInstance().getDebugAdapterServerById(p,"vyx.native.dap");
   var type=ConfigurationTypeUtil.findConfigurationType("DAPConfiguration");
   if(def==null||type==null)throw new ExecutionException("Vyx debugger requires the enabled LSP4IJ plugin.");
   var cfg=(DAPRunConfiguration)type.getConfigurationFactories()[0].createTemplateConfiguration(p);
   cfg.setName(c.getName()+" (Vyx Native DAP)");
   cfg.referTo(def);cfg.setDebugMode(DebugMode.LAUNCH);cfg.setFile(executable.toString());cfg.setWorkingDirectory(c.workingPath().toString());
   var launch=new JsonObject();launch.addProperty("request","launch");launch.addProperty("type","vyx");launch.addProperty("program",executable.toString());launch.addProperty("cwd",c.workingPath().toString());
   JsonArray args=new JsonArray();c.programArgs().forEach(args::add);launch.add("args",args);
   if(VyxSettings.get(p).getState().debugger.equals("gdb"))launch.addProperty("stopAtBeginningOfMainSubprogram",false);else launch.addProperty("stopOnEntry",false);
   var extra=c.environmentVariables();JsonObject envVars=new JsonObject();extra.forEach(envVars::addProperty);launch.add("env",envVars);
   var adapterEnv=new java.util.HashMap<>(extra);if(!c.compiler.isBlank())adapterEnv.put("VYX_COMPILER",c.compiler);
   cfg.setEnvData(com.intellij.execution.configuration.EnvironmentVariablesData.create(adapterEnv,true));
   cfg.setLaunchConfiguration(launch.toString());
   return cfg;
 }
 @Override public void execute(@NotNull ExecutionEnvironment environment)throws ExecutionException{
   var c=(VyxRunType.Config)environment.getRunProfile();var p=c.getProject();
   FileDocumentManager.getInstance().saveAllDocuments();
   new Task.Backgroundable(p,"Building Vyx Debug Target",true){
      private Path executable;
      private ExecutionException problem;
      @Override public void run(@NotNull ProgressIndicator indicator){try{executable=c.buildExecutable(true,indicator);}catch(ExecutionException ex){problem=ex;}}
      @Override public void onSuccess(){
        if(p.isDisposed())return;
        try{if(problem!=null)throw problem;var cfg=createDAP(c,executable);
           ExecutionEnvironmentBuilder.create(p,environment.getExecutor(),cfg).buildAndExecute();
        }catch(ExecutionException ex){Messages.showErrorDialog(p,ex.getMessage(),"Vyx Debug");}
      }
   }.queue();
 }
}
