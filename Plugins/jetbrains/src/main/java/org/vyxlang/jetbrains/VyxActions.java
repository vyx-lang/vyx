package org.vyxlang.jetbrains;
import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.options.ShowSettingsUtil;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.openapi.ui.Messages;
import com.intellij.openapi.fileEditor.FileDocumentManager;
import com.intellij.execution.ExecutionException;
import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.execution.executors.DefaultRunExecutor;
import com.intellij.execution.filters.TextConsoleBuilderFactory;
import com.intellij.execution.process.ColoredProcessHandler;
import com.intellij.execution.ui.*;
import com.intellij.ide.impl.TrustedProjects;
import java.nio.file.Path;
import org.jetbrains.annotations.NotNull;
public final class VyxActions {
 public abstract static class Command extends AnAction {
   private final String verb;private final boolean debug;
   protected Command(String verb,boolean debug){this.verb=verb;this.debug=debug;}
   public void update(@NotNull AnActionEvent e){Project p=e.getProject();e.getPresentation().setEnabled(p!=null&&p.getBasePath()!=null&&TrustedProjects.isTrusted(p));}
   @Override public @NotNull ActionUpdateThread getActionUpdateThread(){return ActionUpdateThread.BGT;}
   public void actionPerformed(@NotNull AnActionEvent e){
     var p=e.getProject();if(p==null)return;
     try{
       VirtualFile f=e.getData(CommonDataKeys.VIRTUAL_FILE);
       Path selected=f!=null&&f.isInLocalFileSystem()?Path.of(f.getPath()):null;
       FileDocumentManager.getInstance().saveAllDocuments();
       var cmd=verb.equals("dap")?VyxCommands.dapProbe(p):VyxCommands.projectCommand(p,verb,selected,debug);
       showProcess(p,cmd,"Vyx "+verb+(debug?" (-g)":""));
     }catch(ExecutionException|RuntimeException ex){Messages.showErrorDialog(p,ex.getMessage(),"Vyx");}
   }
 }
 private static void showProcess(Project p,GeneralCommandLine cmd,String title) throws ExecutionException {
   var handler=new ColoredProcessHandler(VyxCommands.coloredConsole(cmd));var console=TextConsoleBuilderFactory.getInstance().createBuilder(p).getConsole();
   console.attachToProcess(handler);
   var descriptor=new RunContentDescriptor(console,handler,console.getComponent(),title);
   RunContentManager.getInstance(p).showRunContent(DefaultRunExecutor.getRunExecutorInstance(),descriptor);
   handler.startNotify();
 }
 public static final class Build extends Command{public Build(){super("build",false);}}
 public static final class Check extends Command{public Check(){super("check",false);}}
 public static final class Test extends Command{public Test(){super("test",false);}}
 public static final class Run extends Command{public Run(){super("run",false);}}
 public static final class DebugBuild extends Command{public DebugBuild(){super("build",true);}}
 public static final class DapProbe extends Command{public DapProbe(){super("dap",false);}}
 public static final class NewProject extends AnAction{
   @Override public void actionPerformed(@NotNull AnActionEvent e){
      var p=e.getProject();
      int selected=Messages.showChooseDialog(p,"Select a Vyx project template.","New Vyx Project",VyxFileType.ICON,new String[]{"Executable","Library"},"Executable");
      if(selected<0)return;
      var choice=com.intellij.openapi.fileChooser.FileChooser.chooseFile(com.intellij.openapi.fileChooser.FileChooserDescriptorFactory.createSingleFolderDescriptor().withTitle("Choose Vyx Project Directory"),p,null);
      if(choice==null||!choice.isInLocalFileSystem())return;
      try{Path path=Path.of(choice.getPath());VyxProjectGenerator.createFiles(path,selected==1);com.intellij.ide.impl.ProjectUtil.openOrImport(path,p,true);}
      catch(java.io.IOException|RuntimeException ex){Messages.showErrorDialog(p,ex.getMessage(),"Vyx New Project");}
   }
 }
 public static final class Settings extends AnAction{
   public void actionPerformed(@NotNull AnActionEvent e){if(e.getProject()!=null)ShowSettingsUtil.getInstance().showSettingsDialog(e.getProject(),VyxConfigurable.class);}
 }
}
