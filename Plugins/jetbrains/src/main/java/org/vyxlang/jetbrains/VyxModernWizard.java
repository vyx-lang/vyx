package org.vyxlang.jetbrains;

import com.intellij.ide.util.projectWizard.WizardContext;
import com.intellij.ide.wizard.*;
import com.intellij.openapi.project.Project;
import com.intellij.ui.dsl.builder.Panel;
import com.intellij.util.PlatformUtils;
import javax.swing.Icon;
import org.jetbrains.annotations.NotNull;

/** IntelliJ IDEA uses its newer project-wizard extension list, not CLion's directory list. */
public abstract class VyxModernWizard implements GeneratorNewProjectWizard {
 private final boolean library;
 protected VyxModernWizard(boolean library){this.library=library;}
 public static final class Executable extends VyxModernWizard{public Executable(){super(false);}}
 public static final class Library extends VyxModernWizard{public Library(){super(true);}}
 @Override public String getId(){return library?"vyx.library":"vyx.executable";}
 @Override public String getName(){return library?"Vyx Library":"Vyx Executable";}
 @Override public Icon getIcon(){return VyxFileType.ICON;}
 @Override public boolean isEnabled(){return PlatformUtils.isIntelliJ();}
 @Override public NewProjectWizardStep createStep(@NotNull WizardContext context){
   var base=new NewProjectWizardBaseStep(new RootNewProjectWizardStep(context));
   return new AbstractNewProjectWizardStep(base){
       @Override public void setupUI(@NotNull Panel panel){base.setupUI(panel);}
       @Override public void setupProject(@NotNull Project project){
          base.setupProject(project);VyxProjectGenerator.createProject(project,base.getProjectPath(),library);
       }
   };
 }
}
