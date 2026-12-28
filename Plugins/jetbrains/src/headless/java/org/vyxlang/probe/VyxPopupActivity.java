package org.vyxlang.probe;
import com.intellij.openapi.startup.ProjectActivity;
import com.intellij.openapi.project.Project;
import kotlin.Unit;
import kotlin.coroutines.Continuation;
import org.jetbrains.annotations.NotNull;
public final class VyxPopupActivity implements ProjectActivity{
 @Override public Object execute(@NotNull Project p,@NotNull Continuation<? super Unit> continuation){
   try{VyxPopupStarter.runProject(p);}catch(Throwable ex){System.out.println("POPUP_FAILED "+ex);ex.printStackTrace();}
   return Unit.INSTANCE;
 }
}
