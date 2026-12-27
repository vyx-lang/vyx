package org.vyxlang.jetbrains;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.platform.lsp.api.*;
import com.intellij.execution.ExecutionException;
import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.ide.impl.TrustedProjects;
import com.intellij.openapi.actionSystem.*;
import java.util.List;
import org.jetbrains.annotations.NotNull;
public final class VyxLspProvider implements LspIntegrationProvider {
 private static boolean supported(VirtualFile f){String ext=f.getExtension();return f.isInLocalFileSystem()&&("vyx".equals(ext)||"vyi".equals(ext));}
 public void fileOpened(@NotNull Project p,@NotNull VirtualFile file,@NotNull LspClientStarter starter){
   if(supported(file)&&TrustedProjects.isTrusted(p)&&!VyxSettings.get(p).activeLsp4ij())starter.ensureClientStarted(new Descriptor(p));
 }
 public static final class Descriptor extends ProjectWideLspClientDescriptor {
   public Descriptor(Project project){super(project,"Vyx");}
   public boolean isSupportedFile(@NotNull VirtualFile f){return supported(f);}
   public @NotNull String getLanguageId(@NotNull VirtualFile f){return "vyx";}
   public @NotNull GeneralCommandLine createCommandLine() throws ExecutionException{
      if(VyxSettings.get(getProject()).activeLsp4ij())throw new ExecutionException("This project selects LSP4IJ; native LSP is disabled.");
      return VyxCommands.command(getProject(),List.of("lsp"),VyxCommands.projectRoot(getProject()));
   }
 }
 public static final class Restart extends AnAction{
   public void actionPerformed(@NotNull AnActionEvent e){var p=e.getProject();if(p!=null&&TrustedProjects.isTrusted(p)&&!VyxSettings.get(p).activeLsp4ij())LspClientManager.getInstance(p).stopAndRestartClientsIfNeeded(VyxLspProvider.class);}
 }
}
