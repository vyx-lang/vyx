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
 private static boolean isManifest(VirtualFile f){return f!=null&&"Vyx.toml".equals(f.getName());}
 private static boolean source(VirtualFile f){if(f==null)return false;String ext=f.getExtension();return "vyx".equals(ext)||"vyi".equals(ext);}
 private static boolean supported(VirtualFile f){return f!=null&&f.isInLocalFileSystem()&&(source(f)||isManifest(f));}
 public void fileOpened(@NotNull Project p,@NotNull VirtualFile file,@NotNull LspClientStarter starter){
   if(supported(file)&&TrustedProjects.isTrusted(p)&&!VyxSettings.get(p).activeLsp4ij())starter.ensureClientStarted(new Descriptor(p));
 }
 public static final class Descriptor extends ProjectWideLspClientDescriptor {
   public Descriptor(Project project){super(project,"Vyx");}
   public boolean isSupportedFile(@NotNull VirtualFile f){return supported(f);}
   public @NotNull String getLanguageId(@NotNull VirtualFile f){return isManifest(f)?"toml":"vyx";}
   @Override public @NotNull com.intellij.platform.lsp.api.customization.LspCustomization getLspCustomization(){
      return new com.intellij.platform.lsp.api.customization.LspCustomization(){
        @Override public com.intellij.platform.lsp.api.customization.LspCompletionCustomizer getCompletionCustomizer(){return new com.intellij.platform.lsp.api.customization.LspCompletionSupport(){
          @Override public boolean shouldRunCodeCompletion(com.intellij.codeInsight.completion.CompletionParameters p){return source(p.getOriginalFile().getVirtualFile())&&super.shouldRunCodeCompletion(p);}
        };}
        @Override public com.intellij.platform.lsp.api.customization.LspFormattingCustomizer getFormattingCustomizer(){return new com.intellij.platform.lsp.api.customization.LspFormattingSupport(){
          @Override public boolean shouldFormatThisFileExclusivelyByServer(VirtualFile file,boolean first,boolean second){return source(file)&&super.shouldFormatThisFileExclusivelyByServer(file,first,second);}
        };}
        @Override public com.intellij.platform.lsp.api.customization.LspDiagnosticsCustomizer getDiagnosticsCustomizer(){return new com.intellij.platform.lsp.api.customization.LspDiagnosticsSupport(){
          @Override public boolean shouldAskServerForDiagnostics(VirtualFile file){return source(file)&&super.shouldAskServerForDiagnostics(file);}
        };}
        @Override public com.intellij.platform.lsp.api.customization.LspSemanticTokensCustomizer getSemanticTokensCustomizer(){return new com.intellij.platform.lsp.api.customization.LspSemanticTokensSupport(){
          @Override public boolean shouldAskServerForSemanticTokens(com.intellij.psi.PsiFile file){return file.getLanguage()==VyxLanguage.INSTANCE;}
          @Override public List<String> getTokenTypes(){return VyxSemanticColors.TYPES;}
          @Override public List<String> getTokenModifiers(){return VyxSemanticColors.MODIFIERS;}
          @Override public com.intellij.openapi.editor.colors.TextAttributesKey getTextAttributesKey(String token,List<String> modifiers){var key=VyxSemanticColors.forToken(token,modifiers);return key==null?super.getTextAttributesKey(token,modifiers):key;}
        };}
      };}
   public @NotNull GeneralCommandLine createCommandLine() throws ExecutionException{
      if(VyxSettings.get(getProject()).activeLsp4ij())throw new ExecutionException("This project selects LSP4IJ; native LSP is disabled.");
      return VyxCommands.command(getProject(),List.of("lsp"),VyxCommands.projectRoot(getProject()));
   }
 }
 public static final class RestartBridge implements VyxLanguageRestart {
   @Override public boolean lsp4ij(){return false;}
   @Override public void restart(Project p){LspClientManager.getInstance(p).stopAndRestartClientsIfNeeded(VyxLspProvider.class);}
 }
 public static final class Restart extends AnAction{
   public void actionPerformed(@NotNull AnActionEvent e){var p=e.getProject();if(p!=null&&TrustedProjects.isTrusted(p)&&!VyxSettings.get(p).activeLsp4ij())LspClientManager.getInstance(p).stopAndRestartClientsIfNeeded(VyxLspProvider.class);}
 }
}
