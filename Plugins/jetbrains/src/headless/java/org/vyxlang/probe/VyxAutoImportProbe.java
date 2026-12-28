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
public final class VyxAutoImportProbe extends com.intellij.codeInspection.GlobalInspectionTool {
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
   Editor manifest=open(project,m);Document md=manifest.getDocument();edt(()->WriteCommandAction.runWriteCommandAction(project,()->md.insertString(0,"# Unsaved comment preserved\n")));
   if(!FileDocumentManager.getInstance().isDocumentUnsaved(md))throw new AssertionError("Manifest was not dirty");
   Editor src=open(project,vf);PsiFile psi=ReadAction.compute(()->PsiManager.getInstance(project).findFile(vf));
   var loader=PluginManagerCore.getPlugin(PluginId.getId("org.vyxlang.jetbrains")).getPluginClassLoader();
   if(!"1".equals(System.getenv("VYX_AUTOIMPORT_OPTIONAL"))){
     var provider=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider").asSubclass(LspIntegrationProvider.class);
     var mgr=LspClientManager.getInstance(project);waitUntil(()->mgr.getClients(provider).stream().anyMatch(c->c.getState()==LspServerState.Running),"Native LSP not running");
     var client=mgr.getClients(provider).stream().filter(c->c.getState()==LspServerState.Running).findFirst().orElseThrow();
     var caps=client.getDescriptor().getClientCapabilities().getWorkspace();
     if(!Boolean.TRUE.equals(caps.getApplyEdit())||!Boolean.TRUE.equals(caps.getWorkspaceEdit().getDocumentChanges()))throw new AssertionError("Native client doesn't advertise versioned workspace edit");
     waitUntil(()->client.getDocumentVersion(md)>=0,"Manifest was not synchronized");
     int before=client.getDocumentVersion(md);
     edt(()->WriteCommandAction.runWriteCommandAction(project,()->md.insertString(0,"# Later unsaved change\n")));
     waitUntil(()->client.getDocumentVersion(md)>before,"Manifest didChange version did not advance");
     System.out.println("AUTOIMPORT_NATIVE_CAPS version="+before+"->"+client.getDocumentVersion(md)+" applyEdit=true documentChanges=true");
   }else{
     ClassLoader optional=PluginManagerCore.getPlugin(PluginId.getId("com.redhat.devtools.lsp4ij")).getPluginClassLoader();
     var accessorClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServiceAccessor");Object accessor=accessorClass.getMethod("getInstance",Project.class).invoke(null,project);
     java.util.function.Predicate<Object> yes=feature->true;var future=(java.util.concurrent.CompletableFuture<?>)accessorClass.getMethod("getLanguageServers",PsiFile.class,java.util.function.Predicate.class,java.util.function.Predicate.class).invoke(accessor,psi,yes,yes);
     var clients=(List<?>)future.get(20,java.util.concurrent.TimeUnit.SECONDS);if(clients.isEmpty())throw new AssertionError("No LSP4IJ server");
     var mpsi=ReadAction.compute(()->PsiManager.getInstance(project).findFile(m));var mf=(java.util.concurrent.CompletableFuture<?>)accessorClass.getMethod("getLanguageServers",PsiFile.class,java.util.function.Predicate.class,java.util.function.Predicate.class).invoke(accessor,mpsi,yes,yes);
     if(((List<?>)mf.get(20,java.util.concurrent.TimeUnit.SECONDS)).isEmpty())throw new AssertionError("LSP4IJ manifest not mapped");
     System.out.println("AUTOIMPORT_OPTIONAL_MAPPED");
   }
   if("1".equals(System.getenv("VYX_AUTOIMPORT_SYNC_ONLY"))){
     System.out.println("VYX_REAL_AUTOIMPORT_SYNC PASS actual registered manifest buffer version and server connection");return;
   }
   Thread.sleep(800);edt(()->src.getCaretModel().moveToOffset(src.getDocument().getLineStartOffset(1)));type(src,psi,vf,project,"use std.math;");
   waitUntil(()->text(md).contains("std:math"),"Explicit use did not update actual manifest buffer");
   String first=text(md);if(!first.contains("# Unsaved comment preserved\n")||!first.contains("std:math")||!first.matches("(?s).*\\[targets\\.app\\].*?deps\\s*=\\s*\\[[^\\]]*\"math\"[^\\]]*\\].*"))throw new AssertionError("Wrong manifest edit\n"+first);
   if(!first.contains("[targets.other]\nkind=\"exe\"\nsources=[\"other.vyx\"]\n"))throw new AssertionError("Unrelated target changed");
   if(!FileDocumentManager.getInstance().isDocumentUnsaved(md))throw new AssertionError("Manifest dirty buffer forcibly saved");
   System.out.println("AUTOIMPORT_TYPED PASS actual dirty TOML preserved / target isolated");
   edt(()->src.getCaretModel().moveToOffset(src.getDocument().getLineStartOffset(2)));type(src,psi,vf,project,"use std.collec");
   var candidate=new AtomicReference<LookupElement>();var lookup=new AtomicReference<LookupEx>();
   waitUntil(()->{edt(()->{var actual=LookupManager.getActiveLookup(src);if(actual!=null)actual.getItems().stream().filter(i->i.getLookupString().equals("std.collections")).findFirst().ifPresent(i->{candidate.set(i);lookup.set(actual);});});return candidate.get()!=null;},"Native module suggestion did not appear");
   edt(()->{var actual=lookup.get();actual.setCurrentItem(candidate.get());try{actual.getClass().getMethod("finishLookup",char.class).invoke(actual,'\n');}catch(Exception e){throw new RuntimeException(e);}});
   waitUntil(()->text(src.getDocument()).contains("use std.collections"),"Actual suggestion did not insert correct module");
   waitUntil(()->text(md).contains("std:collections"),"Completion command did not apply edit before adding semicolon");
   type(src,psi,vf,project,";");Thread.sleep(800);
   String full=text(md);if(full.indexOf("std:collections")!=full.lastIndexOf("std:collections")||full.indexOf("std:math")!=full.lastIndexOf("std:math"))throw new AssertionError("Duplicate dependency after completing import");
   edt(()->{FileDocumentManager.getInstance().saveDocument(md);FileDocumentManager.getInstance().saveDocument(src.getDocument());});
   if(Files.readString(path.resolve("unrelated.toml")).contains("std:"))throw new AssertionError("Unrelated TOML changed");
   System.out.println("VYX_REAL_AUTOIMPORT PASS actual suggestion + explicit use + versioned dirty manifest + no duplicate + target isolation\n"+full);
 }
}
