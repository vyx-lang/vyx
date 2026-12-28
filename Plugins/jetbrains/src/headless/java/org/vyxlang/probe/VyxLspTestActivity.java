package org.vyxlang.probe;
import com.intellij.openapi.startup.ProjectActivity;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.extensions.PluginId;
import com.intellij.ide.plugins.PluginManagerCore;
import com.intellij.platform.lsp.api.*;
import kotlin.Unit;
import kotlin.coroutines.Continuation;
import org.jetbrains.annotations.NotNull;
/** Test-only startup before LocalInspectionTool acquires a read action; never shipped. */
public final class VyxLspTestActivity implements ProjectActivity {
 public Object execute(@NotNull Project p,@NotNull Continuation<? super Unit> continuation){
   if(System.getenv("VYX_EDITOR_PROTOCOL")==null)return Unit.INSTANCE;
   try{
     ClassLoader loader=PluginManagerCore.getPlugin(PluginId.getId("org.vyxlang.jetbrains")).getPluginClassLoader();
     if("lsp4ij".equals(System.getenv("VYX_EDITOR_PROTOCOL"))){
       ClassLoader optional=PluginManagerCore.getPlugin(PluginId.getId("com.redhat.devtools.lsp4ij")).getPluginClassLoader();
       var settingsClass=loader.loadClass("org.vyxlang.jetbrains.VyxSettings");Object settings=settingsClass.getMethod("get",Project.class).invoke(null,p);Object state=settingsClass.getMethod("getState").invoke(settings);
       System.out.println("VYX_EDITOR_PROTOCOL LSP4IJ setting="+state.getClass().getField("useLsp4ij").get(state)+" active="+settingsClass.getMethod("activeLsp4ij").invoke(settings));
       var managerClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServerManager");Object manager=managerClass.getMethod("getInstance",Project.class).invoke(null,p);
       managerClass.getMethod("start",String.class).invoke(manager,"vyx.lsp4ij");
       var psi=com.intellij.openapi.application.ReadAction.compute(()->{var vf=com.intellij.openapi.vfs.LocalFileSystem.getInstance().findFileByPath(p.getBasePath()+"/main.vyx");return vf==null?null:com.intellij.psi.PsiManager.getInstance(p).findFile(vf);});
       if(psi!=null){var accessorClass=optional.loadClass("com.redhat.devtools.lsp4ij.LanguageServiceAccessor");Object accessor=accessorClass.getMethod("getInstance",Project.class).invoke(null,p);java.util.function.Predicate<Object> yes=feature->true;
         var future=(java.util.concurrent.CompletableFuture<?>)accessorClass.getMethod("getLanguageServers",com.intellij.psi.PsiFile.class,java.util.function.Predicate.class,java.util.function.Predicate.class).invoke(accessor,psi,yes,yes);
         future.whenComplete((result,error)->System.out.println("VYX_EDITOR_PROTOCOL LSP4IJ accessor result="+result+" error="+error));
       }
       System.out.println("VYX_EDITOR_PROTOCOL STARTUP requested real LSP4IJ client");return Unit.INSTANCE;
     }
     var provider=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider").asSubclass(LspIntegrationProvider.class);
     var descriptor=(LspClientDescriptor)loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider$Descriptor").getConstructor(Project.class).newInstance(p);
     LspClientManager.getInstance(p).ensureClientStarted(provider,descriptor);
     System.out.println("VYX_EDITOR_PROTOCOL STARTUP requested real native client");
   }catch(Throwable e){System.out.println("VYX_EDITOR_PROTOCOL STARTUP ERROR "+e);e.printStackTrace();}
   return Unit.INSTANCE;
 }
}
