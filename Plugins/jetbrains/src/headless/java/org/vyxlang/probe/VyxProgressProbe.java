package org.vyxlang.probe;
import com.intellij.openapi.application.*;
import com.intellij.openapi.project.*;
import com.intellij.execution.*;
import com.intellij.execution.executors.DefaultRunExecutor;
import com.intellij.execution.runners.*;
import com.intellij.execution.configurations.*;
import com.intellij.execution.process.*;
import com.intellij.execution.ui.ConsoleView;
import com.intellij.openapi.util.Key;
import java.nio.file.*;
import java.util.concurrent.atomic.AtomicReference;
import java.util.regex.*;

public final class VyxProgressProbe extends com.intellij.codeInspection.GlobalInspectionTool {
 private static final java.util.concurrent.atomic.AtomicBoolean ONCE=new java.util.concurrent.atomic.AtomicBoolean();
 private static void edt(Runnable r){ApplicationManager.getApplication().invokeAndWait(r);}
 @Override public void runInspection(@org.jetbrains.annotations.NotNull com.intellij.analysis.AnalysisScope scope,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.InspectionManager manager,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.GlobalInspectionContext context,@org.jetbrains.annotations.NotNull com.intellij.codeInspection.ProblemDescriptionsProcessor processor){try{runProject(scope.getProject());}catch(Throwable e){throw new AssertionError(e);}}
 private static void verifyProgress(String text,boolean cached){
   var matcher=Pattern.compile("(?m)^\\[(\\d+)/(\\d+)\\] (.+)$").matcher(text);int last=0,total=0,count=0;
   while(matcher.find()){int n=Integer.parseInt(matcher.group(1)),t=Integer.parseInt(matcher.group(2));if(n<=last||t<1||(total!=0&&total!=t)||n>t)throw new AssertionError("Bad monotonic progress: "+text);last=n;total=t;count++;}
   if(count==0||last!=total)throw new AssertionError("No complete progress: "+text);
   if(cached&&!text.contains("Cache "))throw new AssertionError("Warm run no timed cache tasks: "+text);
   if(!Pattern.compile("(?m)^Target app\\noutput: .+\\nDuration: \\d+\\.\\d{3} ms\\nTotal: \\d+\\.\\d{3} ms$").matcher(text).find())throw new AssertionError("Unified target report missing: "+text);
   if(text.contains("work sum")||text.contains("0 executed"))throw new AssertionError("Verbose statistics leaked into default output: "+text);
   if(!Pattern.compile("\\[\\d+\\.\\d{3} ms\\]").matcher(text).find())throw new AssertionError("No measured task time: "+text);
 }
 static void runProject(Project project)throws Exception{
   if(!ONCE.compareAndSet(false,true))return;
   DumbService.getInstance(project).waitForSmartMode();Path root=Path.of(project.getBasePath());
   var type=ConfigurationTypeUtil.findConfigurationType("VyxProject");var cfg=type.getConfigurationFactories()[0].createTemplateConfiguration(project);var c=cfg.getClass();
   c.getField("manifest").set(cfg,root.resolve("Vyx.toml").toString());c.getField("target").set(cfg,"app");c.getField("compiler").set(cfg,System.getenv("VYX_COMPILER"));
   var executor=DefaultRunExecutor.getRunExecutorInstance();
   for(String mode:new String[]{"build","run"}){
     c.getField("mode").set(cfg,mode);cfg.checkConfiguration();var env=ExecutionEnvironmentBuilder.create(executor,cfg).build();
     var output=new AtomicReference<ExecutionResult>();var failure=new AtomicReference<Throwable>();
     edt(()->{try{var state=cfg.getState(executor,env);var result=state.execute(executor,env.getRunner());if(result.getExecutionConsole()==null)throw new AssertionError("Missing actual IDE ConsoleView");result.getExecutionConsole().getComponent();output.set(result);}catch(Throwable ex){failure.set(ex);}});
     if(failure.get()!=null)throw new AssertionError(failure.get());var result=output.get();if(!(result.getExecutionConsole() instanceof ConsoleView console))throw new AssertionError("Not ConsoleView");
     var handler=result.getProcessHandler();var stdout=new StringBuffer();var stderr=new StringBuffer();var colored=new java.util.concurrent.atomic.AtomicInteger();
     handler.addProcessListener(new ProcessAdapter(){@Override public void onTextAvailable(ProcessEvent event,Key type){if(ProcessOutputType.isStdout(type))stdout.append(event.getText());if(ProcessOutputType.isStderr(type)){stderr.append(event.getText());if(type!=ProcessOutputTypes.STDERR)colored.incrementAndGet();}}});
     edt(handler::startNotify);if(!handler.waitFor(45000)||handler.getExitCode()==null||handler.getExitCode()!=0)throw new AssertionError("Actual RunProfile failed "+stdout+"\n"+stderr);
     var actualText=new AtomicReference<String>();edt(()->{try{console.getClass().getMethod("flushDeferredText").invoke(console);actualText.set((String)console.getClass().getMethod("getText").invoke(console));}catch(Exception e){throw new AssertionError(e);}});
     String err=stderr.toString().replace("\r\n","\n"),out=stdout.toString().replace("\r\n","\n"),view=actualText.get().replace("\r\n","\n");
     verifyProgress(err,mode.equals("run"));if(!view.contains("["))throw new AssertionError("IDE ConsoleView missing rendering: "+view);
     if(System.getenv("NO_COLOR")==null&&System.getenv("VYX_COLOR")==null&&colored.get()==0)throw new AssertionError("IDE did not receive ANSI-decoded stderr colors: "+view);
     if(mode.equals("run")&&(!out.contains("VYX_PROGRESS_PROBE")||!view.contains("VYX_PROGRESS_PROBE")))throw new AssertionError("Program stdout not shown in IDE console");
     if(mode.equals("build")&&System.getenv("VYX_BUILD_OUTPUT")==null){
       if(!out.isBlank())throw new AssertionError("Visible IDE build has duplicate raw stdout path: "+out);
       var target=Pattern.compile("(?m)^output: (.+)$").matcher(err);if(!target.find())throw new AssertionError("Missing output path");
       String file=target.group(1);if(view.indexOf(file)<0||view.indexOf(file)!=view.lastIndexOf(file))throw new AssertionError("Expected one rendered target path: "+view);
     }
     if(err.contains("[1/")&&!view.contains("[1/"))throw new AssertionError("Cold progress missing from ConsoleView");
     Files.writeString(root.resolve(mode+".stdout"),out);Files.writeString(root.resolve(mode+".stderr"),err);Files.writeString(root.resolve(mode+".console.txt"),view);
     System.out.println("VYX_PROGRESS_CONSOLE PASS "+mode+" exit0\nSTDERR:\n"+err+"STDOUT:\n"+out+"CONSOLE:\n"+view);
     edt(()->com.intellij.openapi.util.Disposer.dispose(console));
   }
   Path artifact=(Path)c.getMethod("buildExecutable",boolean.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(cfg,false,null);
   if(!Files.isRegularFile(artifact))throw new AssertionError("Receipt artifact invalid");System.out.println("VYX_PROGRESS_RECEIPT PASS "+artifact);
   System.out.println("VYX_REAL_PROGRESS PASS actual RunProfile CommandLineState/ConsoleView plus receipt");
 }
}
