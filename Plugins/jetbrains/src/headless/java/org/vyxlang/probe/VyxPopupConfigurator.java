package org.vyxlang.probe;
import com.intellij.ide.CommandLineInspectionProjectConfigurator;
import com.intellij.openapi.project.Project;
public final class VyxPopupConfigurator implements CommandLineInspectionProjectConfigurator {
 public String getName(){return "Vyx popup probe";}
 public String getDescription(){return "Isolated real typed action verification";}
 public boolean shouldBeInvokedAlongsideActivityTracking(){return true;}
 public void configureProject(Project p,ConfiguratorContext context){try{VyxPopupStarter.runProject(p);}catch(Throwable ex){System.out.println("POPUP_FAILED "+ex);ex.printStackTrace();}}
}
