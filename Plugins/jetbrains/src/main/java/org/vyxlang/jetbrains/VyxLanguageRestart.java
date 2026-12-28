package org.vyxlang.jetbrains;
import com.intellij.openapi.extensions.ExtensionPointName;
import com.intellij.openapi.project.Project;
import com.intellij.ide.impl.TrustedProjects;

/** Core bridge: the selected backend is restarted, without linking optional LSP host SDKs from settings. */
public interface VyxLanguageRestart {
 ExtensionPointName<VyxLanguageRestart> EP=ExtensionPointName.create("org.vyxlang.jetbrains.languageRestart");
 boolean lsp4ij();
 void restart(Project project);
 static boolean active(Project project){
   if(project.isDisposed()||!TrustedProjects.isTrusted(project))return false;
   boolean optional=VyxSettings.get(project).activeLsp4ij();
   return EP.getExtensionList().stream().anyMatch(bridge->bridge.lsp4ij()==optional);
 }
 static void restartSelected(Project project){
   if(project.isDisposed()||!TrustedProjects.isTrusted(project))return;
   boolean optional=VyxSettings.get(project).activeLsp4ij();
   for(var bridge:EP.getExtensionList())if(bridge.lsp4ij()==optional){com.intellij.openapi.diagnostic.Logger.getInstance(VyxLanguageRestart.class).info("Restarting Vyx "+(optional?"LSP4IJ":"native LSP")+" after compiler change: "+VyxSettings.get(project).getState().compilerPath);bridge.restart(project);return;}
 }
}
