package org.vyxlang.jetbrains;

import com.intellij.execution.*;
import com.intellij.execution.configurations.*;
import com.intellij.execution.process.*;
import com.intellij.execution.runners.*;
import com.intellij.openapi.options.*;
import com.intellij.openapi.project.Project;
import com.intellij.util.execution.ParametersListUtil;
import org.jdom.Element;
import javax.swing.*;
import java.awt.GridLayout;
import java.nio.file.*;
import java.util.*;
import org.jetbrains.annotations.NotNull;

public final class VyxRunType extends ConfigurationTypeBase {
 public VyxRunType(){
   super("VyxProject","Vyx","Build or run a native Vyx project",VyxFileType.ICON);
   addFactory(new ConfigurationFactory(this){
      @Override public String getId(){return "Vyx";}
      @Override public RunConfiguration createTemplateConfiguration(Project p){return new Config(p,this,"Vyx");}
   });
 }
 public static final class Config extends RunConfigurationBase<RunConfigurationOptions> {
   public String target="",args="",manifest="",working="",mode="run",compiler="",environment="";
   public boolean passParentEnv=true;public String nativeEnvironmentJson="";
   public Config(Project p,ConfigurationFactory f,String name){super(p,f,name);}
   private static String read(Element e,String name,String fallback){String v=e.getAttributeValue(name);return v==null?fallback:v;}
   @Override public void readExternal(Element e){super.readExternal(e);target=read(e,"vyxTarget","");args=read(e,"vyxArgs","");manifest=read(e,"vyxManifest","");working=read(e,"vyxWorking","");mode=read(e,"vyxMode","run");compiler=read(e,"vyxCompiler","");environment=read(e,"vyxEnvironment","");passParentEnv=Boolean.parseBoolean(read(e,"vyxPassParentEnv","true"));nativeEnvironmentJson=read(e,"vyxEnvironmentJson","");}
   @Override public void writeExternal(Element e){super.writeExternal(e);e.setAttribute("vyxTarget",target);e.setAttribute("vyxArgs",args);e.setAttribute("vyxManifest",manifest);e.setAttribute("vyxWorking",working);e.setAttribute("vyxMode",mode);e.setAttribute("vyxCompiler",compiler);e.setAttribute("vyxEnvironment",environment);e.setAttribute("vyxPassParentEnv",Boolean.toString(passParentEnv));e.setAttribute("vyxEnvironmentJson",nativeEnvironmentJson);}
   private Path resolve(String path,Path base){return path.isBlank()?base:base.resolve(path.replace("$PROJECT_DIR$",getProject().getBasePath())).normalize();}
   public Path manifestPath()throws ExecutionException{Path root=VyxCommands.projectRoot(getProject());Path p=manifest.isBlank()?VyxCommands.resolveManifest(root,root):resolve(manifest,root);if(!Files.isRegularFile(p))throw new ExecutionException("Vyx.toml not found: "+p);return p;}
   public Path workingPath()throws ExecutionException{Path p=resolve(working,manifestPath().getParent());if(!Files.isDirectory(p))throw new ExecutionException("Working directory not found: "+p);return p;}
   public List<String> cli(String operation,boolean debug,Path artifact)throws ExecutionException{
      var params=new ArrayList<String>(List.of(operation,"--manifest",manifestPath().toString(),"-j",Integer.toString(Math.max(1,Math.min(64,VyxSettings.get(getProject()).getState().jobs)))));
      if(!target.isBlank())params.addAll(List.of("--target",target.trim()));
      if(debug)params.add("-g");
      if(artifact!=null)params.addAll(List.of("--artifact-file",artifact.toString()));
      if(operation.equals("run")&&!args.isBlank()){params.add("--");params.addAll(ParametersListUtil.parse(args,false,true));}
      return params;
   }
   public Map<String,String> environmentVariables() throws ExecutionException{
      var result=new LinkedHashMap<String,String>();if(!nativeEnvironmentJson.isBlank()){try{var object=com.google.gson.JsonParser.parseString(nativeEnvironmentJson).getAsJsonObject();for(var entry:object.entrySet())result.put(entry.getKey(),entry.getValue().getAsString());return result;}catch(RuntimeException e){throw new ExecutionException("Invalid environment data.");}}for(String line:environment.split("\\R")){
        if(line.isBlank())continue;int eq=line.indexOf('=');if(eq<=0||!line.substring(0,eq).matches("[A-Za-z_][A-Za-z0-9_]*"))throw new ExecutionException("Environment entries must be KEY=value, one per line.");
        result.put(line.substring(0,eq),line.substring(eq+1));
      }return result;
   }
   public List<String> programArgs(){return ParametersListUtil.parse(args,false,true);}
   public Path buildExecutable(boolean debug,com.intellij.openapi.progress.ProgressIndicator progress)throws ExecutionException{
      Path receipt=null;
      try{
         receipt=Files.createTempFile("vyx-artifact-",".txt");
         var handler=new CapturingProcessHandler(VyxCommands.command(getProject(),cli("build",debug,receipt),manifestPath().getParent(),compiler,environmentVariables()));
         var output=progress==null?handler.runProcess():handler.runProcessWithProgressIndicator(progress);
         if(output.getExitCode()!=0||output.isCancelled())throw new ExecutionException("Vyx build did not succeed:\n"+output.getStderr()+"\n"+output.getStdout());
         Path artifact=Path.of(Files.readString(receipt).strip());
         if(!artifact.isAbsolute())artifact=manifestPath().getParent().resolve(artifact);
         if(!Files.isRegularFile(artifact))throw new ExecutionException("Build did not produce an executable: "+artifact);
         return artifact;
      }catch(java.io.IOException|InvalidPathException e){throw new ExecutionException(e.getMessage(),e);}
      finally{if(receipt!=null)try{Files.deleteIfExists(receipt);}catch(java.io.IOException ignored){}}
   }
   public GeneralCommandLine command()throws ExecutionException{return VyxCommands.command(getProject(),cli(mode,false,null),workingPath(),compiler,environmentVariables());}
   @Override public void checkConfiguration()throws RuntimeConfigurationException{
      try{if(!List.of("run","build","check","test").contains(mode))throw new ExecutionException("Invalid Vyx command.");if(!passParentEnv)throw new ExecutionException("Vyx compiler requires the inherited toolchain environment.");var file=manifestPath();if(Files.size(file)>2*1024*1024)throw new ExecutionException("Manifest exceeds UI validation limit.");var doc=new com.fasterxml.jackson.dataformat.toml.TomlMapper().readTree(file.toFile());var all=doc.path("targets");if(!all.isObject()||all.isEmpty())throw new ExecutionException("No targets defined in manifest.");String chosen=target.isBlank()?doc.path("project").path("default").asText(""):target;if(!chosen.isBlank()&&!all.has(chosen))throw new ExecutionException("Unknown Vyx target: "+chosen);if(mode.equals("run")&&!chosen.isBlank()&&!all.path(chosen).path("kind").asText("exe").equals("exe"))throw new ExecutionException("Run requires an executable target.");command();}catch(java.io.IOException|ExecutionException|RuntimeException e){throw new RuntimeConfigurationError(e.getMessage());}
   }
   @Override public RunProfileState getState(@NotNull Executor executor,@NotNull ExecutionEnvironment env)throws ExecutionException{
      return new CommandLineState(env){@Override protected ProcessHandler startProcess()throws ExecutionException{if(mode.equals("run")&&!working.isBlank()){
            Path executable=buildExecutable(false,com.intellij.openapi.progress.ProgressManager.getInstance().getProgressIndicator());
            return new KillableProcessHandler(new GeneralCommandLine(executable.toString()).withParameters(programArgs()).withWorkDirectory(workingPath().toFile()).withEnvironment(environmentVariables()));
         }
         return new KillableColoredProcessHandler(VyxCommands.coloredConsole(command()));}};
   }
   @Override public boolean excludeCompileBeforeLaunchOption(){return true;}
   @Override public SettingsEditor<Config> getConfigurationEditor(){return new Editor(getProject());}
 }
 private static final class Editor extends SettingsEditor<Config>{
   final Project project;
   final JComboBox<String> target=new JComboBox<>();
   final com.intellij.ui.RawCommandLineEditor args=new com.intellij.ui.RawCommandLineEditor();
   final com.intellij.openapi.ui.TextFieldWithBrowseButton manifest,working,compiler;
   final com.intellij.execution.configuration.EnvironmentVariablesComponent environment;
   final JLabel status=new JLabel();
   final JComboBox<String> mode=new JComboBox<>(new String[]{"run","build","check","test"});
   final javax.swing.Timer refresh;
   Editor(Project p){project=p;manifest=VyxForm.path(p,"Select Vyx.toml",false);working=VyxForm.path(p,"Select Working Directory",true);compiler=VyxForm.path(p,"Select Vyx Compiler",false);environment=new com.intellij.execution.configuration.EnvironmentVariablesComponent(p);environment.setPassParentEnvs(true);args.setDialogCaption("Program Arguments");target.setEditable(false);target.setRenderer(new DefaultListCellRenderer(){@Override public java.awt.Component getListCellRendererComponent(JList<?> list,Object value,int index,boolean selected,boolean focused){return super.getListCellRendererComponent(list,Objects.toString(value,"").isBlank()?"Project default":value,index,selected,focused);}});
     refresh=new javax.swing.Timer(200,e->refreshTargets(target.getSelectedItem()==null?"":target.getSelectedItem().toString()));refresh.setRepeats(false);
     manifest.addDocumentListener(new javax.swing.event.DocumentListener(){public void insertUpdate(javax.swing.event.DocumentEvent e){refresh.restart();}public void removeUpdate(javax.swing.event.DocumentEvent e){refresh.restart();}public void changedUpdate(javax.swing.event.DocumentEvent e){refresh.restart();}});
   }
   void refreshTargets(String previous){
     target.removeAllItems();target.addItem("");
     try{Path root=VyxCommands.projectRoot(project);Path file=manifest.getText().isBlank()?VyxCommands.resolveManifest(root,root):root.resolve(manifest.getText().replace("$PROJECT_DIR$",root.toString())).normalize();
       if(!Files.isRegularFile(file))throw new java.io.IOException("Manifest not found: "+file);
       if(Files.size(file)>2*1024*1024)throw new java.io.IOException("Manifest exceeds 2 MiB UI limit.");
       var doc=new com.fasterxml.jackson.dataformat.toml.TomlMapper().readTree(file.toFile());var names=doc.path("targets");if(!names.isObject()||names.isEmpty())throw new java.io.IOException("No targets defined in manifest.");
       names.fieldNames().forEachRemaining(target::addItem);status.setForeground(com.intellij.ui.JBColor.GRAY);status.setText("Default: "+doc.path("project").path("default").asText("(compiler default)"));
       target.setToolTipText(status.getText());
       if(!previous.isBlank()){for(int i=1;i<target.getItemCount();i++)if(previous.equals(target.getItemAt(i))){target.setSelectedIndex(i);return;}status.setForeground(com.intellij.ui.JBColor.RED);status.setText("Missing target: "+previous);target.addItem(previous);target.setSelectedItem(previous);}
     }catch(Exception ex){status.setForeground(com.intellij.ui.JBColor.RED);status.setText(ex.getMessage());if(!previous.isBlank()){target.addItem(previous);target.setSelectedItem(previous);}}
   }
   @Override protected void resetEditorFrom(Config c){manifest.setText(c.manifest);refresh.stop();refreshTargets(c.target);args.setText(c.args);working.setText(c.working);compiler.setText(c.compiler);try{environment.setEnvs(c.environmentVariables());}catch(ExecutionException ex){environment.setEnvs(Map.of());}environment.setPassParentEnvs(c.passParentEnv);mode.setSelectedItem(c.mode);}
   @Override protected void applyEditorTo(Config c)throws ConfigurationException{c.target=Objects.toString(target.getSelectedItem(),"");c.args=args.getText();c.manifest=manifest.getText().trim();c.working=working.getText().trim();c.compiler=compiler.getText().trim();if(!environment.getEnvFilePaths().isEmpty())throw new ConfigurationException("Vyx run configuration currently accepts explicit environment variables, not .env files.");if(!environment.isPassParentEnvs())throw new ConfigurationException("Vyx compiler/toolchain needs inherited environment; keep Include system environment variables enabled.");var vars=new com.google.gson.JsonObject();environment.getEnvs().forEach(vars::addProperty);c.nativeEnvironmentJson=vars.toString();c.environment="";c.passParentEnv=true;c.mode=(String)mode.getSelectedItem();}
   @Override protected JComponent createEditor(){var panel=VyxForm.create();VyxForm.row(panel,0,"Command:",mode);VyxForm.row(panel,1,"Manifest:",manifest);VyxForm.row(panel,2,"Target:",target);VyxForm.row(panel,3,"",status);VyxForm.row(panel,4,"Program arguments:",args);VyxForm.row(panel,5,"Working directory:",working);VyxForm.row(panel,6,"Compiler override:",compiler);VyxForm.row(panel,7,"Environment:",environment.getComponent());return VyxForm.top(panel);}
   @Override protected void disposeEditor(){refresh.stop();}
 }
}
