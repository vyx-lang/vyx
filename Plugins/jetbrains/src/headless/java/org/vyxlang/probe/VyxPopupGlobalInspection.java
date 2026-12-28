package org.vyxlang.probe;
import com.intellij.codeInspection.*;
import com.intellij.analysis.AnalysisScope;
import org.jetbrains.annotations.NotNull;
public final class VyxPopupGlobalInspection extends GlobalInspectionTool {
 @Override public void runInspection(@NotNull AnalysisScope scope,@NotNull InspectionManager manager,@NotNull GlobalInspectionContext context,@NotNull ProblemDescriptionsProcessor processor){
   try{VyxPopupStarter.runProject(scope.getProject());}catch(Throwable ex){ex.printStackTrace();throw new AssertionError(ex);}
 }
}
