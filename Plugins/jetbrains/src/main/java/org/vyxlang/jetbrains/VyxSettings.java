package org.vyxlang.jetbrains;
import com.intellij.openapi.components.*;
import com.intellij.openapi.project.Project;
import org.jetbrains.annotations.NotNull;
@State(name="VyxWorkspaceSettings",storages=@Storage(StoragePathMacros.WORKSPACE_FILE))
@Service(Service.Level.PROJECT)
public final class VyxSettings implements PersistentStateComponent<VyxSettings.Values> {
 public static final class Values {
   public String compilerPath="";
   public int jobs=2;
   public boolean useLsp4ij=false;
   public String debugger="lldb";
   public String adapterPath="";
   public String debuggerPythonHome="";
 }
 private Values state=new Values();
 private Boolean activeLsp4ij;
 // A project's language client choice is fixed for that open-project
 // lifetime, so changing settings cannot briefly run duplicate servers.
 public synchronized boolean activeLsp4ij(){
   if(activeLsp4ij==null)activeLsp4ij=state.useLsp4ij;
   return activeLsp4ij;
 }
 public static VyxSettings get(Project project){return project.getService(VyxSettings.class);}
 public Values getState(){return state;}
 public void loadState(@NotNull Values state){this.state=state;}
}
