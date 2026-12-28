package org.vyxlang.jetbrains;
import com.intellij.openapi.options.*;
import com.intellij.openapi.project.Project;
import javax.swing.*;
import java.awt.*;
import org.jetbrains.annotations.NotNull;
public final class VyxConfigurable implements SearchableConfigurable {
 private final Project project;
 private final com.intellij.openapi.ui.TextFieldWithBrowseButton compiler,adapter,pythonHome;
 private final JSpinner jobs=new JSpinner(new SpinnerNumberModel(2,1,64,1));
 private final JComboBox<String> debugger=new JComboBox<>(new String[]{"lldb","gdb"});
 private final JCheckBox lsp4ij=new JCheckBox("Use optional LSP4IJ client (reopen project to change)");
 private JPanel panel;private final JLabel compilerVersion=new JLabel("Compiler version: not selected");
 private void updateCompilerVersion(){
   try{var resolved=VyxCommands.resolveCompiler(compiler.getText().trim(),System.getenv());var parent=resolved.getParent();var file=parent==null||parent.getParent()==null?null:parent.getParent().resolve("version.txt");String version="version metadata unavailable";
     if(file!=null&&java.nio.file.Files.isRegularFile(file)&&java.nio.file.Files.size(file)<=16384){try(var lines=java.nio.file.Files.lines(file)){version=lines.findFirst().orElse(version).strip();}}
     boolean dev=parent!=null&&parent.getParent()!=null&&java.nio.file.Files.isRegularFile(parent.getParent().resolve("LOCAL-DEVELOPMENT.txt"));compilerVersion.setText("Selected SDK: "+version+(dev?" (local dev)":""));compilerVersion.setToolTipText(resolved.toString());
   }catch(Exception e){compilerVersion.setText("Selected SDK: compiler unavailable");compilerVersion.setToolTipText(e.getMessage());}
 }
 public VyxConfigurable(Project project){this.project=project;compiler=VyxForm.path(project,"Select Vyx Compiler",false);adapter=VyxForm.path(project,"Select DAP Adapter",false);pythonHome=VyxForm.path(project,"Select Python runtime directory for LLDB",true);compiler.addDocumentListener(new javax.swing.event.DocumentListener(){public void insertUpdate(javax.swing.event.DocumentEvent e){updateCompilerVersion();}public void removeUpdate(javax.swing.event.DocumentEvent e){updateCompilerVersion();}public void changedUpdate(javax.swing.event.DocumentEvent e){updateCompilerVersion();}});}
 public @NotNull String getId(){return "org.vyxlang.jetbrains.settings";}
 public @NotNull String getDisplayName(){return "Vyx";}
 public JComponent createComponent(){
   panel=VyxForm.create();
   VyxForm.row(panel,0,"Compiler executable:",compiler);
   var manage=new JButton("Manage Vyx SDK…");manage.addActionListener(e->VyxSdkDialog.open(project,compiler::setText));
   VyxForm.row(panel,1,"Version:",compilerVersion);
   VyxForm.row(panel,2,"SDK:",VyxForm.left(manage));
   VyxForm.row(panel,3,"Parallel jobs:",VyxForm.left(jobs));VyxForm.row(panel,4,"DAP backend:",VyxForm.left(debugger));VyxForm.row(panel,5,"DAP adapter:",adapter);
   VyxForm.row(panel,6,"LLDB Python home (optional):",pythonHome);
   VyxForm.row(panel,7,"Language service:",lsp4ij);
   VyxForm.row(panel,8,"",new JLabel("Empty adapter: verified SDK, IDE LLDB-DAP, then PATH. Python home applies only to the debugger."));
   reset();updateCompilerVersion();try{VyxCommands.resolveCompiler(compiler.getText().trim(),System.getenv());}catch(Exception ex){manage.setText("Compiler not found — Choose or Download…");}return VyxForm.top(panel);
 } public boolean isModified(){var s=VyxSettings.get(project).getState();return !compiler.getText().trim().equals(s.compilerPath)||!adapter.getText().trim().equals(s.adapterPath)||!pythonHome.getText().trim().equals(s.debuggerPythonHome==null?"":s.debuggerPythonHome)||!debugger.getSelectedItem().equals(s.debugger)||(Integer)jobs.getValue()!=s.jobs||lsp4ij.isSelected()!=s.useLsp4ij;}
 public void reset(){var s=VyxSettings.get(project).getState();compiler.setText(s.compilerPath);adapter.setText(s.adapterPath);pythonHome.setText(s.debuggerPythonHome==null?"":s.debuggerPythonHome);debugger.setSelectedItem(s.debugger);jobs.setValue(Math.max(1,Math.min(64,s.jobs)));lsp4ij.setSelected(s.useLsp4ij);}
 public void apply() throws ConfigurationException {
   if(!compiler.getText().trim().isEmpty()){try{VyxCommands.resolveCompiler(compiler.getText().trim(),System.getenv());}catch(com.intellij.execution.ExecutionException ex){throw new ConfigurationException(ex.getMessage());}}
   if(!adapter.getText().isBlank())try{var path=java.nio.file.Path.of(adapter.getText().trim());if(!path.isAbsolute()||!java.nio.file.Files.isRegularFile(path))throw new IllegalArgumentException("Select an existing absolute adapter executable.");}catch(RuntimeException ex){throw new ConfigurationException(ex.getMessage());}
   if(!pythonHome.getText().isBlank())try{var path=java.nio.file.Path.of(pythonHome.getText().trim());if(!path.isAbsolute()||!java.nio.file.Files.isDirectory(path))throw new IllegalArgumentException("Select an existing absolute Python runtime directory.");}catch(RuntimeException ex){throw new ConfigurationException(ex.getMessage());}
   var settings=VyxSettings.get(project);var s=settings.getState();
   // Preserve this open project's active backend before persisting the next-open selection.
   settings.activeLsp4ij();
   String oldCompiler=s.compilerPath,newCompiler=compiler.getText().trim();s.compilerPath=newCompiler;
   try{if(!newCompiler.equals(oldCompiler))VyxLanguageRestart.restartSelected(project);}
   catch(RuntimeException ex){s.compilerPath=oldCompiler;throw new ConfigurationException("Could not restart the Vyx language server for the selected compiler. "+ex.getMessage());}
   s.adapterPath=adapter.getText().trim();s.debuggerPythonHome=pythonHome.getText().trim();s.debugger=(String)debugger.getSelectedItem();s.jobs=(Integer)jobs.getValue();s.useLsp4ij=lsp4ij.isSelected();
 }
}
