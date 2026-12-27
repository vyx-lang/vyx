package org.vyxlang.jetbrains;
import com.intellij.openapi.options.*;
import com.intellij.openapi.project.Project;
import javax.swing.*;
import java.awt.*;
import org.jetbrains.annotations.NotNull;
public final class VyxConfigurable implements SearchableConfigurable {
 private final Project project;
 private final com.intellij.openapi.ui.TextFieldWithBrowseButton compiler,adapter;
 private final JSpinner jobs=new JSpinner(new SpinnerNumberModel(2,1,64,1));
 private final JComboBox<String> debugger=new JComboBox<>(new String[]{"lldb","gdb"});
 private final JCheckBox lsp4ij=new JCheckBox("Use optional LSP4IJ client (reopen project to change)");
 private JPanel panel;
 public VyxConfigurable(Project project){this.project=project;compiler=VyxForm.path(project,"Select Vyx Compiler",false);adapter=VyxForm.path(project,"Select DAP Adapter",false);}
 public @NotNull String getId(){return "org.vyxlang.jetbrains.settings";}
 public @NotNull String getDisplayName(){return "Vyx";}
 public JComponent createComponent(){
   panel=VyxForm.create();
   VyxForm.row(panel,0,"Compiler executable:",compiler);
   var manage=new JButton("Manage Vyx SDK…");manage.addActionListener(e->VyxSdkDialog.open(project,compiler::setText));
   VyxForm.row(panel,1,"SDK:",VyxForm.left(manage));
   VyxForm.row(panel,2,"Parallel jobs:",VyxForm.left(jobs));VyxForm.row(panel,3,"DAP backend:",VyxForm.left(debugger));VyxForm.row(panel,4,"DAP adapter:",adapter);
   VyxForm.row(panel,5,"Language service:",lsp4ij);
   VyxForm.row(panel,6,"",new JLabel("Empty compiler: VYX_COMPILER, VYX_HOME, PATH."));
   reset();try{VyxCommands.resolveCompiler(compiler.getText().trim(),System.getenv());}catch(Exception ex){manage.setText("Compiler not found — Choose or Download…");}return VyxForm.top(panel);
 } public boolean isModified(){var s=VyxSettings.get(project).getState();return !compiler.getText().trim().equals(s.compilerPath)||!adapter.getText().trim().equals(s.adapterPath)||!debugger.getSelectedItem().equals(s.debugger)||(Integer)jobs.getValue()!=s.jobs||lsp4ij.isSelected()!=s.useLsp4ij;}
 public void reset(){var s=VyxSettings.get(project).getState();compiler.setText(s.compilerPath);adapter.setText(s.adapterPath);debugger.setSelectedItem(s.debugger);jobs.setValue(Math.max(1,Math.min(64,s.jobs)));lsp4ij.setSelected(s.useLsp4ij);}
 public void apply() throws ConfigurationException {
   if(!compiler.getText().trim().isEmpty()){try{VyxCommands.resolveCompiler(compiler.getText().trim(),System.getenv());}catch(com.intellij.execution.ExecutionException ex){throw new ConfigurationException(ex.getMessage());}}
   if(!adapter.getText().isBlank())try{var path=java.nio.file.Path.of(adapter.getText().trim());if(!path.isAbsolute()||!java.nio.file.Files.isRegularFile(path))throw new IllegalArgumentException("Select an existing absolute adapter executable.");}catch(RuntimeException ex){throw new ConfigurationException(ex.getMessage());}
   var s=VyxSettings.get(project).getState();s.compilerPath=compiler.getText().trim();s.adapterPath=adapter.getText().trim();s.debugger=(String)debugger.getSelectedItem();s.jobs=(Integer)jobs.getValue();s.useLsp4ij=lsp4ij.isSelected();
 }
}
