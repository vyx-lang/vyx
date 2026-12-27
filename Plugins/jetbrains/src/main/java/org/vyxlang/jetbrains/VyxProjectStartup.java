package org.vyxlang.jetbrains;

import com.intellij.execution.RunManager;
import com.intellij.execution.configurations.ConfigurationTypeUtil;
import com.intellij.ide.impl.TrustedProjects;
import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.startup.ProjectActivity;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.dataformat.toml.TomlMapper;
import kotlin.Unit;
import kotlin.coroutines.Continuation;
import org.jetbrains.annotations.NotNull;
import java.nio.file.*;
import java.util.Iterator;

/** Discover the manifest default target in a trusted project, preserving existing configurations. */
public final class VyxProjectStartup implements ProjectActivity {
 @Override public Object execute(@NotNull Project p,@NotNull Continuation<? super Unit> continuation){
   try{
     if(p.getBasePath()==null||!TrustedProjects.isTrusted(p))return Unit.INSTANCE;
     Path manifest=Path.of(p.getBasePath(),"Vyx.toml");if(!Files.isRegularFile(manifest))return Unit.INSTANCE;
     var target=discoverDefault(manifest);
     if(target!=null)ApplicationManager.getApplication().invokeLater(()->{if(!p.isDisposed()&&TrustedProjects.isTrusted(p))addDefault(p,target);});
   }catch(java.io.IOException|RuntimeException ex){com.intellij.openapi.diagnostic.Logger.getInstance(VyxProjectStartup.class).warn("Unable to detect Vyx manifest target",ex);}
   return Unit.INSTANCE;
 }
 public record Target(String name,boolean executable){}
 public static Target discoverDefault(Path file)throws java.io.IOException{
   JsonNode document=new TomlMapper().readTree(file.toFile());
   JsonNode targets=document.path("targets");
   if(!targets.isObject())return null;
   String name=document.path("project").path("default").asText("");
   if(name.isBlank()) {
     Iterator<String> it=targets.fieldNames();String first=it.hasNext()?it.next():"";
     if(!first.isEmpty()&&!it.hasNext())name=first;
   }
   if(name.isBlank()||!targets.has(name))return null;
   return new Target(name,targets.path(name).path("kind").asText("exe").equals("exe"));
 }
 public static void addDefault(Project p,Target target){
   var manager=RunManager.getInstance(p);var type=ConfigurationTypeUtil.findConfigurationType(VyxRunType.class);
   if(!manager.getConfigurationsList(type).isEmpty())return;
   String name=manager.suggestUniqueName(target.executable?"Vyx Run":"Vyx Build",type);
   var entry=manager.createConfiguration(name,type.getConfigurationFactories()[0]);
   var cfg=(VyxRunType.Config)entry.getConfiguration();cfg.target=target.name;cfg.mode=target.executable?"run":"build";
   manager.addConfiguration(entry);
   if(manager.getSelectedConfiguration()==null)manager.setSelectedConfiguration(entry);
 }
}
