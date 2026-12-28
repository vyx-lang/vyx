package org.vyxlang.probe;

import com.intellij.openapi.application.*;
import com.intellij.ide.plugins.PluginManagerCore;
import com.intellij.openapi.extensions.PluginId;
import com.intellij.openapi.project.*;
import com.intellij.openapi.vfs.*;
import com.intellij.openapi.fileEditor.*;
import com.intellij.openapi.editor.*;
import com.intellij.openapi.editor.actionSystem.TypedAction;
import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.command.WriteCommandAction;
import com.intellij.psi.*;
import com.intellij.codeInsight.lookup.*;
import com.intellij.platform.lsp.api.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;

/** Actual isolated IDE document synchronization, native lookup and workspace edit integration. */
public final class VyxUfcsProbe extends com.intellij.codeInspection.GlobalInspectionTool {
 private static final java.util.concurrent.atomic.AtomicBoolean ONCE=new java.util.concurrent.atomic.AtomicBoolean();
 private static void edt(Runnable r){ApplicationManager.getApplication().invokeAndWait(r);}
 private static void waitUntil(java.util.function.BooleanSupplier fn,String label)throws Exception{
   for(int attempt=0;attempt<180;attempt++){if(fn.getAsBoolean())return;Thread.sleep(150);}
   throw new AssertionError(label);
 }
 private static String text(Document d){return ReadAction.compute(d::getText);}
 private static Editor open(Project project,VirtualFile vf){
   var editor=new AtomicReference<Editor>();edt(()->{var opened=FileEditorManager.getInstance(project).openTextEditor(new OpenFileDescriptor(project,vf),true);
     if(opened==null){var document=FileDocumentManager.getInstance().getDocument(vf);opened=EditorFactory.getInstance().createEditor(document,project,vf,false);}editor.set(opened);});return editor.get();
 }
 private static void type(Editor editor,PsiFile psi,VirtualFile file,Project project,String value){
   DataContext ctx=id->{if(id.equals(CommonDataKeys.PROJECT.getName()))return project;if(id.equals(CommonDataKeys.EDITOR.getName()))return editor;if(id.equals(CommonDataKeys.PSI_FILE.getName()))return psi;if(id.equals(CommonDataKeys.VIRTUAL_FILE.getName()))return file;return null;};
   for(char c:value.toCharArray())edt(()->TypedAction.getInstance().actionPerformed(editor,c,ctx));
 }
 @Override public void runInspection(@org.jetbrains.annotations.NotNull com.intellij.analysis.AnalysisScope scope,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.InspectionManager manager,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.GlobalInspectionContext context,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.ProblemDescriptionsProcessor processor){
   try{runProject(scope.getProject());}catch(Throwable ex){ex.printStackTrace();throw new AssertionError(ex);}
 }
 static void runProject(Project project)throws Exception{
   if(!ONCE.compareAndSet(false,true))return;
   Path path=Path.of(project.getBasePath());DumbService.getInstance(project).waitForSmartMode();
   var fs=LocalFileSystem.getInstance();VirtualFile m=fs.refreshAndFindFileByNioFile(path.resolve("Vyx.toml")),vf=fs.refreshAndFindFileByNioFile(path.resolve("main.vyx"));
   Editor src=open(project,vf);PsiFile psi=ReadAction.compute(()->PsiManager.getInstance(project).findFile(vf));
   var loader=PluginManagerCore.getPlugin(PluginId.getId("org.vyxlang.jetbrains")).getPluginClassLoader();
   if(!"1".equals(System.getenv("VYX_AUTOIMPORT_OPTIONAL"))){
     var provider=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider").asSubclass(LspIntegrationProvider.class);
     var mgr=LspClientManager.getInstance(project);waitUntil(()->mgr.getClients(provider).stream().anyMatch(c->c.getState()==LspServerState.Running),"Native LSP not running");
     var client=mgr.getClients(provider).stream().filter(c->c.getState()==LspServerState.Running).findFirst().orElseThrow();
     var caps=client.getDescriptor().getClientCapabilities().getWorkspace();
     if(!Boolean.TRUE.equals(caps.getApplyEdit())||!Boolean.TRUE.equals(caps.getWorkspaceEdit().getDocumentChanges()))throw new AssertionError("Native client doesn't advertise versioned workspace edit");
     System.out.println("UFCS_NATIVE_RUNNING");
   }else{
     ClassLoader optional=PluginManagerCore.getPlugin(PluginId.getId("com.redhat.devtools.lsp4ij")).getPluginClassLoader();
     var accessorClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServiceAccessor");Object accessor=accessorClass.getMethod("getInstance",Project.class).invoke(null,project);
     java.util.function.Predicate<Object> yes=feature->true;var future=(java.util.concurrent.CompletableFuture<?>)accessorClass.getMethod("getLanguageServers",PsiFile.class,java.util.function.Predicate.class,java.util.function.Predicate.class).invoke(accessor,psi,yes,yes);
     var clients=(List<?>)future.get(20,java.util.concurrent.TimeUnit.SECONDS);if(clients.isEmpty())throw new AssertionError("No LSP4IJ server");
     System.out.println("UFCS_OPTIONAL_RUNNING");
   }
   Thread.sleep(800);
   String base=text(src.getDocument());
   String[][] cases={{"m3.to_string()","m3",".","to_string","m3.to_string()","MyStruct"},
       {"m3.to_string()","m3",".to","to_string","m3.to_string()","MyStruct"}};
   for(String[] c:cases){
     String source=base.replace(c[0],c[1]);
     edt(()->WriteCommandAction.runWriteCommandAction(project,()->{src.getDocument().setText(source);src.getCaretModel().moveToOffset(base.indexOf(c[0])+c[1].length());}));
     Thread.sleep(450);type(src,psi,vf,project,c[2]);
     var candidate=new AtomicReference<LookupElement>();var lookup=new AtomicReference<LookupEx>();
     waitUntil(()->{edt(()->{var actual=LookupManager.getActiveLookup(src);if(actual!=null){
        var items=actual.getItems();var target=items.stream().filter(i->i.getLookupString().equals(c[3])||i.getLookupString().startsWith(c[3]+"(")).findFirst();
        if(target.isPresent()){
          var labels=items.stream().map(LookupElement::getLookupString).toList();
          if(c[2].equals(".")&&!labels.stream().anyMatch(i->i.startsWith("matmul")))throw new AssertionError("Matrix real method absent");
          if(labels.stream().filter(i->i.equals("to_string")||i.startsWith("to_string(")).count()!=1)throw new AssertionError("duplicate UFCS candidate");
          if(labels.stream().anyMatch(i->List.of("main","print","MyStruct","mat","mat2","m3").contains(i)))throw new AssertionError("unrelated global candidate: "+labels);
          var presentation=new LookupElementPresentation();target.get().renderElement(presentation);
          System.out.println("UFCS_LOOKUP "+c[1]+c[2]+" => "+labels+" presentation="+presentation.getItemText()+" "+presentation.getTailText()+" "+presentation.getTypeText());
          candidate.set(target.get());lookup.set(actual);
        }
     }});return candidate.get()!=null;},"Natural trigger did not show member "+c[1]+c[2]+c[3]);
     edt(()->{var actual=lookup.get();actual.setCurrentItem(candidate.get());try{actual.getClass().getMethod("finishLookup",char.class).invoke(actual,'\n');}catch(Exception e){throw new RuntimeException(e);}});
     waitUntil(()->text(src.getDocument()).contains(c[4]),"Inserted completion missing parentheses: "+c[4]);
     String actual=text(src.getDocument());if(!actual.equals(base))throw new AssertionError("Invalid accepted source for "+c[3]+"\n"+actual);
     System.out.println("UFCS_ACCEPT PASS "+c[1]+c[2]+c[3]);
   }
   edt(()->{FileDocumentManager.getInstance().saveDocument(src.getDocument());});
   System.out.println("VYX_REAL_UFCS PASS exact user source natural dot and partial prefix acceptance");
 }
}
