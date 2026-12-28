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
 @Override public com.redhat.devtools.lsp4ij.client.features.LSPClientFeatures createClientFeatures(){
   return new com.redhat.devtools.lsp4ij.client.features.LSPClientFeatures()
     .setCompletionFeature(new com.redhat.devtools.lsp4ij.client.features.LSPCompletionFeature(){
       @Override public boolean isSupported(com.intellij.psi.PsiFile file){return file.getLanguage()==VyxLanguage.INSTANCE&&super.isSupported(file);}
     }).setDiagnosticFeature(new com.redhat.devtools.lsp4ij.client.features.LSPDiagnosticFeature(){
       @Override public boolean isSupported(com.intellij.psi.PsiFile file){return file.getLanguage()==VyxLanguage.INSTANCE&&super.isSupported(file);}
     }).setFormattingFeature(new com.redhat.devtools.lsp4ij.client.features.LSPFormattingFeature(){
       @Override public boolean isSupported(com.intellij.psi.PsiFile file){return file.getLanguage()==VyxLanguage.INSTANCE&&super.isSupported(file);}
     }).setSemanticTokensFeature(new com.redhat.devtools.lsp4ij.client.features.LSPSemanticTokensFeature(){
      @Override public Boolean getAugmentsSyntaxTokens(){return true;}
      @Override public List<com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenType> getCustomSemanticTokenTypes(){return List.of(new com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenType("functionCall","function"),new com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenType("mutable","variable"));}
      @Override public List<com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenModifier> getCustomSemanticTokenModifiers(){return List.of(new com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenModifier("functionCall",null),new com.redhat.devtools.lsp4ij.features.semanticTokens.LSPSemanticTokenModifier("mutable","modification"));}
      @Override public com.intellij.openapi.editor.colors.TextAttributesKey getTextAttributesKey(String type,List<String> modifiers,com.intellij.psi.PsiFile file){var key=VyxSemanticColors.forToken(type,modifiers);return key==null?super.getTextAttributesKey(type,modifiers,file):key;}
   });
 }
 public static final class RestartBridge implements VyxLanguageRestart {
   @Override public boolean lsp4ij(){return true;}
   @Override public void restart(Project p){
     var manager=LanguageServerManager.getInstance(p);
     var started=manager.getStartedLanguageServers("vyx.lsp4ij");
     // The wrapper performs its own coordinated stop/start. Calling start directly before stop
     // has completed can leave two server processes connected to the same editor.
     var wrappers=new java.util.LinkedHashSet<LanguageServerWrapper>();
     for(var item:started)wrappers.add(item.getServerWrapper());
     for(var wrapper:wrappers)wrapper.restart();
   }
 }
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
       try{var command=VyxCommands.command(project,List.of("lsp"),VyxCommands.projectRoot(project));com.intellij.openapi.diagnostic.Logger.getInstance(VyxLsp4ijFactory.class).info("Starting Vyx LSP4IJ compiler "+command.getExePath());setCommandLine(command);}
       catch(ExecutionException ex){throw new CannotStartProcessException(ex);}
       super.start();
     }
   };
 }
}
