package org.vyxlang.probe;

import com.intellij.openapi.application.*;
import com.intellij.ide.impl.ProjectUtil;
import com.intellij.ide.plugins.PluginManagerCore;
import com.intellij.openapi.extensions.PluginId;
import com.intellij.openapi.project.*;
import com.intellij.openapi.vfs.*;
import com.intellij.openapi.fileEditor.*;
import com.intellij.openapi.editor.*;
import com.intellij.openapi.editor.actionSystem.TypedAction;
import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.actionSystem.impl.SimpleDataContext;
import com.intellij.openapi.command.WriteCommandAction;
import com.intellij.psi.*;
import com.intellij.codeInsight.CodeInsightSettings;
import com.intellij.codeInsight.lookup.*;
import com.intellij.codeInsight.completion.*;
import com.intellij.platform.lsp.api.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;

/** Isolated real IDE typed action / automatic lookup probe (no manual completion invocation). */
public final class VyxPopupStarter implements ApplicationStarter {
 private static final java.util.concurrent.atomic.AtomicBoolean ONCE=new java.util.concurrent.atomic.AtomicBoolean();
 @Override public boolean isHeadless(){return true;}
 @Override public int getRequiredModality(){return NOT_IN_EDT;}
 private static void edt(Runnable r){ApplicationManager.getApplication().invokeAndWait(r);}
 @Override public void main(List<String> args){
   try{run(args);System.exit(0);}catch(Throwable ex){ex.printStackTrace();System.exit(1);}
 }
 private static void run(List<String> argv)throws Exception{
   Path path=Path.of(argv.get(argv.size()-1));
   Project project=ProjectUtil.openOrImport(path,null,true);if(project==null)throw new AssertionError("Project open failed");
   runProject(project);
 }
 static void runProject(Project project)throws Exception{
   if(!ONCE.compareAndSet(false,true))return;
   Path path=Path.of(project.getBasePath());
   System.out.println("POPUP_RUN_CONTEXT readLock="+ApplicationManager.getApplication().holdsReadLock()+" EDT="+ApplicationManager.getApplication().isDispatchThread());
   DumbService.getInstance(project).waitForSmartMode();
   VirtualFile vf=LocalFileSystem.getInstance().refreshAndFindFileByNioFile(path.resolve("main.vyx"));
   if(vf==null)throw new AssertionError("Missing fixture");
   var holder=new AtomicReference<Editor>();
   var psiHolder=new AtomicReference<PsiFile>();
   edt(()->{
     PsiFile psi=PsiManager.getInstance(project).findFile(vf);psiHolder.set(psi);
     Editor editor=FileEditorManager.getInstance(project).openTextEditor(new OpenFileDescriptor(project,vf),true);
     if(editor==null){Document document=FileDocumentManager.getInstance().getDocument(vf);editor=EditorFactory.getInstance().createEditor(document,project,vf,false);}
     holder.set(editor);int at=editor.getDocument().getText().indexOf("let a=")+"let a=".length();editor.getCaretModel().moveToOffset(at);
     System.out.println("POPUP_EDITOR actual "+editor.getClass()+" showing="+editor.getComponent().isShowing()+" settings="+CodeInsightSettings.getInstance().AUTO_POPUP_COMPLETION_LOOKUP+" unit="+ApplicationManager.getApplication().isUnitTestMode()+" file="+psi.getLanguage().getID());
   });
   Editor editor=holder.get();PsiFile psi=psiHolder.get();
   var loader=PluginManagerCore.getPlugin(PluginId.getId("org.vyxlang.jetbrains")).getPluginClassLoader();
   String nextCompiler=System.getenv("VYX_POPUP_NEW_COMPILER");
   if("1".equals(System.getenv("VYX_POPUP_OPTIONAL"))) {
     ClassLoader optional=PluginManagerCore.getPlugin(PluginId.getId("com.redhat.devtools.lsp4ij")).getPluginClassLoader();
     Class<?> managerClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServerManager");
     Object manager=managerClass.getMethod("getInstance",Project.class).invoke(null,project);
     var accessorClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServiceAccessor");Object accessor=accessorClass.getMethod("getInstance",Project.class).invoke(null,project);
     java.util.function.Predicate<Object> yes=feature->true;
     var future=(java.util.concurrent.CompletableFuture<?>)accessorClass.getMethod("getLanguageServers",PsiFile.class,java.util.function.Predicate.class,java.util.function.Predicate.class).invoke(accessor,psi,yes,yes);
     var current=(List<?>)future.get(20,java.util.concurrent.TimeUnit.SECONDS);if(current.isEmpty())throw new AssertionError("No LSP4IJ server");
     var item=current.get(0);var oldServer=item.getClass().getMethod("getServer").invoke(item);var oldWrapper=item.getClass().getMethod("getServerWrapper").invoke(item);
     var oldCaps=item.getClass().getMethod("getServerCapabilities").invoke(item);boolean oldSemantic=oldCaps.getClass().getMethod("getSemanticTokensProvider").invoke(oldCaps)!=null;
     if(oldSemantic)throw new AssertionError("Expected old SDK, got new");
     System.out.println("POPUP_LSP4IJ_RUNNING oldHasSemantic="+oldSemantic);
     if(nextCompiler!=null&&!nextCompiler.isBlank()){
       edt(()->{try{
         Class<?> configurable=loader.loadClass("org.vyxlang.jetbrains.VyxConfigurable");Object ui=configurable.getConstructor(Project.class).newInstance(project);configurable.getMethod("createComponent").invoke(ui);
         var compiler=configurable.getDeclaredField("compiler");compiler.setAccessible(true);((com.intellij.openapi.ui.TextFieldWithBrowseButton)compiler.get(ui)).setText(nextCompiler);var versionLabel=configurable.getDeclaredField("compilerVersion");versionLabel.setAccessible(true);String version=((javax.swing.JLabel)versionLabel.get(ui)).getText();Path root=Path.of(nextCompiler).getParent().getParent();String expected=Files.readAllLines(root.resolve("version.txt")).get(0).strip();boolean dev=Files.isRegularFile(root.resolve("LOCAL-DEVELOPMENT.txt"));if(!version.contains(expected)||dev&&!version.contains("local dev"))throw new AssertionError("Actual selected SDK metadata missing: "+version);System.out.println("POPUP_VISIBLE_VERSION PASS "+version);
       configurable.getMethod("apply").invoke(ui);configurable.getMethod("disposeUIResources").invoke(ui);
       }catch(Exception e){throw new RuntimeException(e);}});
       boolean restarted=false;
       for(int attempt=0;attempt<160&&!restarted;attempt++){
         var started=(List<?>)managerClass.getMethod("getStartedLanguageServers",String.class).invoke(manager,"vyx.lsp4ij");
         for(Object next:started){Object caps=next.getClass().getMethod("getServerCapabilities").invoke(next);if(caps==null)continue;Object server=next.getClass().getMethod("getServer").invoke(next);
           if(server!=null&&server!=oldServer&&caps.getClass().getMethod("getSemanticTokensProvider").invoke(caps)!=null){restarted=true;break;}}
         if(!restarted)Thread.sleep(100);
       }
       if(!restarted)throw new AssertionError("Optional LSP4IJ failed same-project compiler restart");
       System.out.println("POPUP_RESTART PASS optional LSP4IJ oldHasSemantic=false newHasSemantic=true newServerIdentity");
     }
   } else {   var provider=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider").asSubclass(LspIntegrationProvider.class);
   var manager=LspClientManager.getInstance(project);
   for(int i=0;i<100&&manager.getClients(provider).stream().noneMatch(c->c.getState()==LspServerState.Running);i++)Thread.sleep(100);
   if(manager.getClients(provider).stream().noneMatch(c->c.getState()==LspServerState.Running))throw new AssertionError("Actual editor did not start native LSP");
   System.out.println("POPUP_LSP_RUNNING "+manager.getClients(provider).stream().map(c->c.getDescriptor().toString()+" "+c.getState()).toList());

   if(nextCompiler!=null&&!nextCompiler.isBlank()){
     var old=manager.getClients(provider).stream().filter(c->c.getState()==LspServerState.Running).findFirst().orElseThrow();
     String oldPath=old.getDescriptor().createCommandLine().getExePath();
     if(old.getInitializeResult().getCapabilities().getSemanticTokensProvider()!=null)throw new AssertionError("Old SDK unexpectedly reports semantic tokens");
     edt(()->{try{
       Class<?> configurable=loader.loadClass("org.vyxlang.jetbrains.VyxConfigurable");Object ui=configurable.getConstructor(Project.class).newInstance(project);configurable.getMethod("createComponent").invoke(ui);
       var compiler=configurable.getDeclaredField("compiler");compiler.setAccessible(true);((com.intellij.openapi.ui.TextFieldWithBrowseButton)compiler.get(ui)).setText(nextCompiler);var versionLabel=configurable.getDeclaredField("compilerVersion");versionLabel.setAccessible(true);String version=((javax.swing.JLabel)versionLabel.get(ui)).getText();Path root=Path.of(nextCompiler).getParent().getParent();String expected=Files.readAllLines(root.resolve("version.txt")).get(0).strip();boolean dev=Files.isRegularFile(root.resolve("LOCAL-DEVELOPMENT.txt"));if(!version.contains(expected)||dev&&!version.contains("local dev"))throw new AssertionError("Actual selected SDK metadata missing: "+version);System.out.println("POPUP_VISIBLE_VERSION PASS "+version);
       configurable.getMethod("apply").invoke(ui);configurable.getMethod("disposeUIResources").invoke(ui);
     }catch(Exception e){throw new RuntimeException(e);}});
     LspClient replacement=null;
     for(int attempt=0;attempt<160&&replacement==null;attempt++){
       for(var c:manager.getClients(provider))if(c!=old&&c.getState()==LspServerState.Running)replacement=c;
       if(replacement==null)Thread.sleep(100);
     }
     if(replacement==null||old.getState()!=LspServerState.ShutdownNormally)throw new AssertionError("Compiler Apply failed to replace old client: old="+old.getState()+" new="+replacement);
     String newPath=replacement.getDescriptor().createCommandLine().getExePath();
     if(oldPath.equals(newPath)||!Path.of(newPath).normalize().equals(Path.of(nextCompiler).resolveSibling("vyxc-native.exe").normalize())||replacement.getInitializeResult().getCapabilities().getSemanticTokensProvider()==null)throw new AssertionError("Wrong restarted compiler: "+newPath);
     System.out.println("POPUP_RESTART PASS old="+oldPath+" "+old.getState()+" new="+newPath+" "+replacement.getState()+" oldHasSemantic=false newHasSemantic=true");
   }
   }   DataContext context=id->{if(id.equals(CommonDataKeys.PROJECT.getName()))return project;if(id.equals(CommonDataKeys.EDITOR.getName()))return editor;if(id.equals(CommonDataKeys.PSI_FILE.getName()))return psi;if(id.equals(CommonDataKeys.VIRTUAL_FILE.getName()))return vf;return null;};
   for(char c:new char[]{'M','y'}){
     edt(()->TypedAction.getInstance().actionPerformed(editor,c,context));
     Thread.sleep(300);
   }
   System.out.println("POPUP_TYPED "+editor.getDocument().getText());
   var found=new AtomicReference<LookupElement>();var lookupHolder=new AtomicReference<LookupEx>();
   for(int attempt=0;attempt<80&&found.get()==null;attempt++){
     edt(()->{
       LookupEx lookup=LookupManager.getActiveLookup(editor);
       var process=CompletionService.getCompletionService().getCurrentCompletion();
       if(lookup!=null){System.out.println("POPUP_LOOKUP auto="+(process==null?"none":process.isAutopopupCompletion())+" items="+lookup.getItems().stream().map(LookupElement::getLookupString).limit(12).toList());
          if(process!=null&&!process.isAutopopupCompletion())throw new AssertionError("Manual rather than automatic popup");
          lookup.getItems().stream().filter(item->item.getLookupString().startsWith("MyStruct")).findFirst().ifPresent(item->{lookupHolder.set(lookup);found.set(item);});
       }
     });Thread.sleep(125);
   }
   if(found.get()==null)throw new AssertionError("Automatic lookup did not show MyStruct after real typing");
   edt(()->{var lookup=lookupHolder.get();lookup.setCurrentItem(found.get());
      try{lookup.getClass().getMethod("finishLookup",char.class).invoke(lookup,'\n');}catch(Exception ex){throw new RuntimeException(ex);}
   });
   Thread.sleep(400);
   String accepted=editor.getDocument().getText();
   System.out.println("POPUP_ACCEPTED "+accepted);
   if(!accepted.contains("let a=MyStruct")||!accepted.contains("field1:")||!accepted.contains("field2:"))throw new AssertionError("Struct snippet not expanded");
   edt(()->{
      var template=com.intellij.codeInsight.template.impl.TemplateManagerImpl.getTemplateState(editor);
      if(template==null||template.isFinished())throw new AssertionError("Completion did not start live template");
      System.out.println("POPUP_TABSTOP_1 "+template.getCurrentVariableRange());
      TypedAction.getInstance().actionPerformed(editor,'1',context);template.nextTab();
      if(template.isFinished())throw new AssertionError("Expected second field tabstop");
      System.out.println("POPUP_TABSTOP_2 "+template.getCurrentVariableRange());
      for(char c:"2.5".toCharArray())TypedAction.getInstance().actionPerformed(editor,c,context);
      template.nextTab();if("1".equals(System.getenv("VYX_POPUP_OPTIONAL"))&&!"1".equals(System.getenv("VYX_POPUP_REQUIRE_END_TABSTOP"))){
        com.intellij.openapi.editor.actionSystem.EditorActionManager.getInstance().getActionHandler(IdeActions.ACTION_EDITOR_MOVE_LINE_END).execute(editor,editor.getCaretModel().getCurrentCaret(),context);
        System.out.println("POPUP_OPTIONAL_END used real End action after last template placeholder");
      }TypedAction.getInstance().actionPerformed(editor,';',context);
   });
   String filled=editor.getDocument().getText();System.out.println("POPUP_FILLED "+filled);
   if(!filled.contains("let a=MyStruct { field1: 1, field2: 2.5 };"))throw new AssertionError("Live snippet tabstops did not produce valid structure: "+filled);
   System.out.println("VYX_REAL_AUTOPOPUP PASS");
 }
}
