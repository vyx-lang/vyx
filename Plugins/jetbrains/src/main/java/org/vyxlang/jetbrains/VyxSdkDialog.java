package org.vyxlang.jetbrains;
import com.intellij.openapi.application.PathManager;
import com.intellij.openapi.fileChooser.*;
import com.intellij.openapi.progress.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.ui.Messages;
import java.nio.file.Path;
import java.util.*;
import java.util.function.Consumer;

final class VyxSdkDialog {
 static void open(Project project,Consumer<String> select) {
   int choice=Messages.showChooseDialog(project,"Choose an installed compiler or download a verified official Vyx release for "+VyxSdkManager.host()+".","Vyx SDK",VyxFileType.ICON,new String[]{"Download Latest","Choose Release","Browse Local Compiler","Use Installed SDK","Cancel"},"Download Latest");
   if(choice==2){var f=FileChooser.chooseFile(FileChooserDescriptorFactory.singleFile().withTitle("Select Vyx Compiler"),project,null);if(f!=null&&f.isInLocalFileSystem())try{select.accept(VyxCommands.resolveCompiler(f.getPath(),System.getenv()).toString());}catch(Exception ex){Messages.showErrorDialog(project,ex.getMessage(),"Vyx SDK");}return;}
   if(choice==3){try{Path base=Path.of(PathManager.getConfigPath(),"vyx-sdk");if(!java.nio.file.Files.isDirectory(base)){Messages.showInfoMessage(project,"No managed SDK has been installed.","Vyx SDK");return;}var compilers=new java.util.ArrayList<Path>();var labels=new java.util.ArrayList<String>();try(var list=java.nio.file.Files.list(base)){for(Path dir:list.sorted().toList()){if(dir.getFileName().toString().startsWith("."))continue;Path bin=dir.resolve("bin/"+(VyxSdkManager.host().startsWith("windows")?"vyxc.exe":"vyxc"));if(java.nio.file.Files.isRegularFile(bin)&&java.nio.file.Files.isRegularFile(dir.resolve("version.txt"))){compilers.add(bin);String version=java.nio.file.Files.readString(dir.resolve("version.txt")).lines().findFirst().orElse("");labels.add(version+" — "+dir.getFileName());}}}
      if(compilers.isEmpty()){Messages.showInfoMessage(project,"No managed SDK has been installed.","Vyx SDK");return;}
      int i=Messages.showChooseDialog(project,"Choose a managed SDK.","Installed Vyx SDKs",VyxFileType.ICON,labels.toArray(String[]::new),labels.get(0));if(i>=0)select.accept(compilers.get(i).toString());
    }catch(Exception ex){Messages.showErrorDialog(project,ex.getMessage(),"Vyx SDK");}return;}
   if(choice!=0&&choice!=1)return;
   new Task.Backgroundable(project,"Reading official Vyx releases",true){
     List<VyxSdkManager.Release> releases=List.of();Exception failure;
     @Override public void run(ProgressIndicator p){try{releases=VyxSdkManager.releases(choice==0,p);}catch(com.intellij.openapi.progress.ProcessCanceledException ex){throw ex;}catch(Exception ex){failure=ex;}}
     @Override public void onSuccess(){if(project.isDisposed())return;if(failure!=null){Messages.showErrorDialog(project,"Cannot read official Vyx releases. Retry or browse a local compiler.\n"+failure.getMessage(),"Vyx SDK");return;}
       if(releases.isEmpty()){Messages.showErrorDialog(project,"No verified SDK release assets found for "+VyxSdkManager.host()+". Browse a local compiler instead.","Vyx SDK");return;}
       VyxSdkManager.Release selected;
       if(choice==0)selected=releases.get(0);else{String[] options=releases.stream().map(Object::toString).toArray(String[]::new);int i=Messages.showChooseDialog(project,"Choose an official release.","Vyx SDK Version",VyxFileType.ICON,options,options[0]);if(i<0)return;selected=releases.get(i);}
       Path destination=Path.of(PathManager.getConfigPath(),"vyx-sdk");
       int yes=Messages.showYesNoDialog(project,"Download "+selected+" ("+selected.archive().size()/1048576+" MiB) from github.com, verify its SHA-256 and install into\n"+destination+"?\n"+(selected.sidecarOnly()?"GitHub API digest unavailable; verification uses the official SHA-256 sidecar only.\n":"Both GitHub asset digest and official SHA-256 sidecar will be verified.\n")+"No system PATH modification or execution.","Install Vyx SDK",Messages.getQuestionIcon());if(yes!=Messages.YES)return;
       install(project,select,selected,destination);
     }
   }.queue();
 }
 static void install(Project project,Consumer<String> select,VyxSdkManager.Release release,Path destination){
   new Task.Backgroundable(project,"Installing verified Vyx SDK",true){
     Path compiler;Exception failure;
     @Override public void run(ProgressIndicator p){try{p.setText("Downloading official release");p.setIndeterminate(false);compiler=VyxSdkManager.install(release,destination,p);}catch(com.intellij.openapi.progress.ProcessCanceledException ex){throw ex;}catch(Exception ex){failure=ex;}}
     @Override public void onSuccess(){if(project.isDisposed())return;if(failure!=null)Messages.showErrorDialog(project,"Vyx SDK installation failed: "+failure.getMessage(),"Vyx SDK");else select.accept(compiler.toString());}
   }.queue();
 }
}
