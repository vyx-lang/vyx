package org.vyxlang.jetbrains;
import com.intellij.openapi.project.Project;
import com.intellij.ide.impl.TrustedProjects;
import com.intellij.execution.ExecutionException;
import com.redhat.devtools.lsp4ij.*;
import com.redhat.devtools.lsp4ij.server.*;
import org.jetbrains.annotations.NotNull;
import java.util.List;

/** Optional LSP client for IDE products where the built-in LSP module is absent. */
public final class VyxLsp4ijFactory implements LanguageServerFactory, LanguageServerEnablementSupport {
 @Override public boolean isEnabled(@NotNull Project project){
   return TrustedProjects.isTrusted(project)&&VyxSettings.get(project).activeLsp4ij();
 }
 @Override public void setEnabled(boolean enabled,@NotNull Project project){
   // Applied at next project open to preserve exclusive client ownership.
   VyxSettings.get(project).getState().useLsp4ij=enabled;
 }
 @Override public @NotNull StreamConnectionProvider createConnectionProvider(@NotNull Project project){
   return new OSProcessStreamConnectionProvider(){
     @Override public synchronized void start() throws CannotStartProcessException{
       if(!isEnabled(project))throw new CannotStartProcessException("Vyx LSP4IJ is disabled for this open project. Choose it in Settings > Vyx, then close/reopen the project.");
       try{setCommandLine(VyxCommands.command(project,List.of("lsp"),VyxCommands.projectRoot(project)));}
       catch(ExecutionException ex){throw new CannotStartProcessException(ex);}
       super.start();
     }
   };
 }
}
