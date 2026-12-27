package org.vyxlang.probe;
import com.intellij.codeInspection.*;
import com.intellij.openapi.fileTypes.SyntaxHighlighterFactory;
import com.intellij.psi.PsiFile;
import org.jetbrains.annotations.NotNull;
/** Test-only inspection, never packaged into the actual Vyx plugin. */
public final class VyxSmokeInspection extends LocalInspectionTool {
 static final java.util.concurrent.atomic.AtomicBoolean LIVE_TESTED=new java.util.concurrent.atomic.AtomicBoolean();
 static void layout(java.awt.Container root){root.doLayout();for(java.awt.Component child:root.getComponents())if(child instanceof java.awt.Container c)layout(c);}
 static void collect(java.awt.Container root,java.util.List<com.intellij.openapi.ui.TextFieldWithBrowseButton> result){for(var child:root.getComponents()){if(child instanceof com.intellij.openapi.ui.TextFieldWithBrowseButton path)result.add(path);if(child instanceof java.awt.Container c)collect(c,result);}}
 static void collectCombos(java.awt.Container root,java.util.List<javax.swing.JComboBox> result){for(var child:root.getComponents()){if(child instanceof javax.swing.JComboBox combo)result.add(combo);if(child instanceof java.awt.Container c)collectCombos(c,result);}}
 public ProblemDescriptor[] checkFile(@NotNull PsiFile file,@NotNull InspectionManager mgr,boolean onTheFly){
   if(!file.getName().endsWith(".vyx"))return ProblemDescriptor.EMPTY_ARRAY;
   var highlighter=SyntaxHighlighterFactory.getSyntaxHighlighter(file.getLanguage(),file.getProject(),file.getVirtualFile());
   String evidence="VYX_SMOKE language="+file.getLanguage().getID()+" fileType="+file.getFileType().getName()+" highlighter="+highlighter.getClass().getName();
   System.out.println(evidence);
   var entries=com.intellij.openapi.extensions.ExtensionPointName.<com.intellij.platform.DirectoryProjectGenerator<?>>create("com.intellij.directoryProjectGenerator").getExtensionList();
   var names=entries.stream().map(com.intellij.platform.DirectoryProjectGenerator::getName).toList();
   if(!names.contains("Vyx Executable")||!names.contains("Vyx Library"))throw new AssertionError("Missing generator: "+names);
   var type=com.intellij.execution.configurations.ConfigurationTypeUtil.findConfigurationType("VyxProject");
   if(type==null||!type.getDisplayName().equals("Vyx"))throw new AssertionError("Missing Vyx run configuration type");
   var modern=com.intellij.ide.wizard.GeneratorNewProjectWizard.EP_NAME.getExtensionList().stream().filter(w->w.getId().startsWith("vyx.")).toList();
   if(modern.size()!=2||com.intellij.util.PlatformUtils.isIntelliJ()&&modern.stream().anyMatch(w->!w.isEnabled()))throw new AssertionError("IDEA generator registration "+modern);
   System.out.println("VYX_MODERN_WIZARD PASS "+modern.stream().map(w->w.getId()+":"+w.isEnabled()).toList());
   var debug=com.intellij.execution.runners.ProgramRunner.findRunnerById("VyxNativeDAP");
   if(com.intellij.openapi.actionSystem.ActionManager.getInstance().getAction("Vyx.NewProject")==null)throw new AssertionError("Missing fallback new project action");
   if(debug==null)throw new AssertionError("Missing optional Vyx debug runner");
   System.out.println("VYX_WIZARD_REGISTRY PASS "+names+" RunConfigurationType="+type.getId()+" runner="+debug.getRunnerId());
   try {
     var cls=entries.stream().filter(it->it.getName().equals("Vyx Executable")).findFirst().orElseThrow().getClass().getSuperclass();
     var path=java.nio.file.Files.createTempDirectory("vyx-wizard-smoke-");
     cls.getMethod("createFiles",java.nio.file.Path.class,boolean.class).invoke(null,path,false);
     if(!java.nio.file.Files.isRegularFile(path.resolve("Vyx.toml"))||!java.nio.file.Files.isRegularFile(path.resolve("src/main.vyx")))throw new AssertionError("Template not created");
     var lib=java.nio.file.Files.createTempDirectory("vyx-library-smoke-");
     cls.getMethod("createFiles",java.nio.file.Path.class,boolean.class).invoke(null,lib,true);
     if(!java.nio.file.Files.isRegularFile(lib.resolve("src/lib.vyx")))throw new AssertionError("Library not created");
     System.out.println("VYX_WIZARD_FILES PASS "+path+" "+lib);
     var config=type.getConfigurationFactories()[0].createTemplateConfiguration(file.getProject());
     var c=config.getClass();c.getField("manifest").set(config,path.resolve("Vyx.toml").toString());c.getField("target").set(config,"app");
     c.getField("args").set(config,"--test \"quoted argument\"");
     c.getField("compiler").set(config,System.getenv("VYX_COMPILER"));
     c.getField("environment").set(config,"VYX_EDITOR_SMOKE=actual value");

     var command=(com.intellij.execution.configurations.GeneralCommandLine)c.getMethod("command").invoke(config);
     if(!"actual value".equals(command.getEnvironment().get("VYX_EDITOR_SMOKE")))throw new AssertionError("Environment forwarding");
     if(!command.getParametersList().getList().contains("quoted argument"))throw new AssertionError("Argument parsing");
     var saved=new org.jdom.Element("configuration");config.writeExternal(saved);
     var restored=type.getConfigurationFactories()[0].createTemplateConfiguration(file.getProject());restored.readExternal(saved);
     if(!c.getField("manifest").get(restored).equals(path.resolve("Vyx.toml").toString()))throw new AssertionError("Run config serialization");
     if(!debug.canRun(com.intellij.execution.executors.DefaultDebugExecutor.EXECUTOR_ID,config))throw new AssertionError("Debug runner does not accept Vyx");
     var actual=command.createProcess();String output=new String(actual.getInputStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
     String errors=new String(actual.getErrorStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
     if(!actual.waitFor(60,java.util.concurrent.TimeUnit.SECONDS)||actual.exitValue()!=0||!output.contains("Hello, Vyx!"))throw new AssertionError(output+" "+errors);
     System.out.println("VYX_RUN_CONFIG PASS "+command.getCommandLineString()+" output=Hello, Vyx!");
     var auto=com.intellij.execution.RunManager.getInstance(file.getProject()).getConfigurationSettingsList(type);
     if(auto.size()!=1||!auto.get(0).getConfiguration().getClass().getField("target").get(auto.get(0).getConfiguration()).equals("main"))throw new AssertionError("Automatic existing project target not registered: "+auto);
     System.out.println("VYX_EXISTING_PROJECT PASS default=main "+auto.get(0).getName());

     var exe=(java.nio.file.Path)c.getMethod("buildExecutable",boolean.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(config,true,null);
     var dap=debug.getClass().getMethod("createDAP",c,java.nio.file.Path.class).invoke(null,config,exe);
     var launch=(String)dap.getClass().getMethod("getLaunchConfiguration").invoke(dap);
     if(!launch.contains("VYX_EDITOR_SMOKE")||!launch.contains("actual value")||!launch.contains("quoted argument")||!launch.contains("program"))throw new AssertionError("DAP launch arguments "+launch);
     System.out.println("VYX_DAP_CONFIG PASS "+launch);
     if("1".equals(System.getenv("VYX_TEST_LIVE_SDK"))&&LIVE_TESTED.compareAndSet(false,true)){
       Class<?> sdk=c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxSdkManager");var releases=(java.util.List<?>)sdk.getMethod("releases",boolean.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(null,true,null);
       Object release=releases.get(0);var installed=(java.nio.file.Path)sdk.getMethod("install",release.getClass(),java.nio.file.Path.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(null,release,java.nio.file.Files.createTempDirectory("vyx-live-sdk-headless-"),null);
       if(!java.nio.file.Files.isRegularFile(installed))throw new AssertionError("Live SDK install did not create compiler");
       System.out.println("VYX_LIVE_SDK PASS "+release+" compiler="+installed);
     }
     try {
      javax.swing.SwingUtilities.invokeAndWait(()->{
       try{
        com.intellij.openapi.options.SettingsEditor editor=config.getConfigurationEditor();editor.resetFrom(config);var form=editor.getComponent();
        var configClass=c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxConfigurable");c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxSdkManager");
        var settings=(com.intellij.openapi.options.Configurable)configClass.getConstructor(com.intellij.openapi.project.Project.class).newInstance(file.getProject());
        var settingsForm=settings.createComponent();
        for(var view:java.util.List.of(form,settingsForm)){
          view.setSize(900,700);layout(view);
          var paths=new java.util.ArrayList<com.intellij.openapi.ui.TextFieldWithBrowseButton>();collect(view,paths);
          if(paths.size()<2)throw new AssertionError("Native browse fields missing: "+paths.size());
          for(var item:paths)if(item.getHeight()>60||item.getHeight()<15||item.getButton().getActionListeners().length==0)throw new AssertionError("Invalid browse row height/listener "+item.getHeight()+" "+item.getButton().getActionListeners().length);
          var xs=paths.stream().map(x->javax.swing.SwingUtilities.convertPoint(x.getParent(),x.getLocation(),view).x).toList();if(xs.stream().mapToInt(Integer::intValue).max().orElse(0)-xs.stream().mapToInt(Integer::intValue).min().orElse(0)>5)throw new AssertionError("Misaligned form fields "+xs);
          System.out.println("VYX_FORM PASS "+paths.size()+" native browse rows "+paths.stream().map(x->Integer.toString(x.getHeight())).toList()+" left="+xs);
        }
        var combos=new java.util.ArrayList<javax.swing.JComboBox>();collectCombos(form,combos);
        if(combos.stream().noneMatch(combo->java.util.stream.IntStream.range(0,combo.getItemCount()).anyMatch(i->"app".equals(combo.getItemAt(i)))))throw new AssertionError("Manifest target dropdown missing app");
        settings.disposeUIResources();editor.dispose();
       }catch(Exception ex){throw new AssertionError(ex);}
      });
     }catch(Exception ex){throw new AssertionError(ex);}


   }catch(Exception ex){throw new AssertionError(ex);}

   if(!file.getLanguage().getID().equals("Vyx")||!file.getFileType().getName().equals("Vyx")||!highlighter.getClass().getName().contains("VyxHighlighterFactory"))throw new AssertionError(evidence);
   return new ProblemDescriptor[]{mgr.createProblemDescriptor(file,evidence,(LocalQuickFix)null,ProblemHighlightType.GENERIC_ERROR_OR_WARNING,onTheFly)};
 }
}
