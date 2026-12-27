package org.vyxlang.jetbrains;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.ui.TextFieldWithBrowseButton;
import com.intellij.openapi.fileChooser.FileChooserDescriptorFactory;
import com.intellij.util.ui.JBUI;
import com.intellij.ui.components.JBTextField;
import javax.swing.*;
import java.awt.*;

final class VyxForm {
 static TextFieldWithBrowseButton path(Project p,String title,boolean directory) {
   var field=new TextFieldWithBrowseButton(new JBTextField(32));
   field.addBrowseFolderListener(p,(directory?FileChooserDescriptorFactory.singleDir():FileChooserDescriptorFactory.singleFile()).withTitle(title));
   return field;
 }
 static JPanel create(){JPanel panel=new JPanel(new GridBagLayout());panel.setBorder(JBUI.Borders.empty(8));return panel;}
 static void row(JPanel panel,int y,String label,JComponent input) {
   GridBagConstraints c=new GridBagConstraints();c.gridy=y;c.gridx=0;c.anchor=GridBagConstraints.NORTHWEST;c.insets=JBUI.insets(4,0,4,12);
   JLabel title=new JLabel(label);title.setLabelFor(input);panel.add(title,c);
   c.gridx=1;c.weightx=1;c.fill=GridBagConstraints.HORIZONTAL;c.insets=JBUI.insets(3,0,3,0);panel.add(input,c);
 }
 static JPanel left(JComponent input){JPanel row=new JPanel(new FlowLayout(FlowLayout.LEFT,0,0));row.add(input);return row;}
 static JPanel top(JPanel content) {JPanel outer=new JPanel(new BorderLayout());outer.add(content,BorderLayout.NORTH);return outer;}
}
