package org.vyxlang.jetbrains;

import com.intellij.platform.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.openapi.module.Module;
import com.intellij.openapi.vfs.LocalFileSystem;
import com.intellij.facet.ui.ValidationResult;
import com.intellij.execution.RunManager;
import com.intellij.execution.configurations.ConfigurationTypeUtil;
import javax.swing.*;
import java.nio.file.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

public abstract class VyxProjectGenerator extends DirectoryProjectGeneratorBase<Boolean> {
 private final boolean library;
 protected VyxProjectGenerator(boolean library) {this.library=library;}
 public static final class Executable extends VyxProjectGenerator { public Executable(){super(false);} }
 public static final class Library extends VyxProjectGenerator { public Library(){super(true);} }
 @Override public String getName(){return library?"Vyx Library":"Vyx Executable";}
 @Override public String getDescription(){return library?"Create a Vyx static library":"Create a native Vyx application";}
 @Override public Icon getLogo(){return VyxFileType.ICON;}
 @Override public ProjectGeneratorPeer<Boolean> createPeer(){return new GeneratorPeerImpl<>(library,new JLabel(getDescription()));}
 @Override public ValidationResult validate(String path){
   try{Path root=Path.of(path);if(Files.exists(root.resolve("Vyx.toml"))||Files.exists(root.resolve("src").resolve(library?"lib.vyx":"main.vyx")))return new ValidationResult("A Vyx project or source already exists at this location.");}
   catch(RuntimeException e){return new ValidationResult("Invalid Vyx project location.");}
   return ValidationResult.OK;
 }
 public static void createFiles(Path root,boolean library)throws IOException {
   Files.createDirectories(root);
   Path source=root.resolve("src").resolve(library?"lib.vyx":"main.vyx");
   Path manifest=root.resolve("Vyx.toml");
   if(Files.exists(manifest)||Files.exists(source))throw new FileAlreadyExistsException("A Vyx project or source already exists.");
   if(Files.exists(source.getParent(),LinkOption.NOFOLLOW_LINKS)){if(Files.isSymbolicLink(source.getParent())||!Files.isDirectory(source.getParent(),LinkOption.NOFOLLOW_LINKS)||!source.getParent().toRealPath().startsWith(root.toRealPath()))throw new IOException("src directory is not a real directory inside the project");}
   else Files.createDirectory(source.getParent());
   String name=root.getFileName().toString().replaceAll("[^a-zA-Z0-9_]","_");
   if(name.isBlank()||Character.isDigit(name.charAt(0)))name="vyx_"+name;
   String target=library?"lib":"app";
   String text="[project]\nname = \""+name+"\"\ndefault = \""+target+"\"\n\n[targets."+target+"]\nkind = \""+(library?"static":"exe")+"\"\nsources = [\"src/"+source.getFileName()+"\"]\n";
   String code=library?"module vyx_library;\n\npub fn add(a: i32, b: i32) -> i32 {\n    return a + b;\n}\n":"module vyx_application;\n\nfn main() -> i32 {\n    let value = 20;\n    print(\"Hello, Vyx!\\n\");\n    return 0;\n}\n";
   Files.writeString(source,code,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
   try{Files.writeString(manifest,text,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);}catch(IOException e){Files.deleteIfExists(source);throw e;}
 }
 @Override public void generateProject(Project project,VirtualFile baseDir,Boolean settings,Module module){
   createProject(project,Path.of(baseDir.getPath()),library);
 }
 public static void createProject(Project project,Path root,boolean library){
   try{createFiles(root,library);}catch(IOException ex){throw new IllegalStateException("Cannot create Vyx project: "+ex.getMessage(),ex);}
   LocalFileSystem.getInstance().refreshAndFindFileByNioFile(root);
   RunManager manager=RunManager.getInstance(project);
   var factory=ConfigurationTypeUtil.findConfigurationType(VyxRunType.class).getConfigurationFactories()[0];
   var entry=manager.createConfiguration(library?"Vyx Build":"Vyx Run",factory);
   var cfg=(VyxRunType.Config)entry.getConfiguration();cfg.target=library?"lib":"app";cfg.mode=library?"build":"run";
   manager.addConfiguration(entry);manager.setSelectedConfiguration(entry);
 }
}
