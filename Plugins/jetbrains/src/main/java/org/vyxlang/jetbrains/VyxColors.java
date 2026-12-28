package org.vyxlang.jetbrains;
import com.intellij.openapi.options.colors.*;
import com.intellij.openapi.editor.colors.TextAttributesKey;
import com.intellij.openapi.fileTypes.SyntaxHighlighter;
import javax.swing.Icon;
import java.util.Map;
import org.jetbrains.annotations.NotNull;
public final class VyxColors implements ColorSettingsPage {
  public Icon getIcon(){return VyxFileType.ICON;}
  public @NotNull SyntaxHighlighter getHighlighter(){return new VyxHighlighterFactory.Highlighter();}
  public @NotNull String getDemoText(){return "module <module>hello</module>;\n// Documentation\nstruct <type>Point</type> { <field>x</field>: i32 }\nconst <const>LIMIT</const>: i32 = 42;\npub fn <fn>sum</fn>(<param>value</param>: i32) -> i32 {\n    var <mut>total</mut> = <param>value</param>;\n    let <var>point</var> = <type>Point</type> { <field>x</field>: <mut>total</mut> };\n    <builtin>print</builtin>(\"hello\");\n    return <call>sum</call>(<var>point</var>.<field>x</field>);\n}\n";}
  public Map<String,TextAttributesKey> getAdditionalHighlightingTagToDescriptorMap(){return VyxSemanticColors.demoTags();}
  public AttributesDescriptor @NotNull [] getAttributeDescriptors(){return new AttributesDescriptor[]{
    new AttributesDescriptor("Keyword",VyxHighlighterFactory.KEYWORD),new AttributesDescriptor("Type",VyxHighlighterFactory.TYPE),
    new AttributesDescriptor("Number",VyxHighlighterFactory.NUMBER),new AttributesDescriptor("String",VyxHighlighterFactory.STRING),
    new AttributesDescriptor("Line comment",VyxHighlighterFactory.LINE_COMMENT),new AttributesDescriptor("Block comment",VyxHighlighterFactory.BLOCK_COMMENT),
    new AttributesDescriptor("Operator",VyxHighlighterFactory.OPERATOR),new AttributesDescriptor("Attribute",VyxHighlighterFactory.ATTRIBUTE),
    new AttributesDescriptor("Symbols//Module",VyxSemanticColors.MODULE),new AttributesDescriptor("Symbols//User type",VyxSemanticColors.TYPE),new AttributesDescriptor("Symbols//Field",VyxSemanticColors.FIELD),
    new AttributesDescriptor("Symbols//Function declaration",VyxSemanticColors.FUNCTION),new AttributesDescriptor("Symbols//Function call",VyxSemanticColors.CALL),new AttributesDescriptor("Symbols//Local variable",VyxSemanticColors.VARIABLE),new AttributesDescriptor("Symbols//Mutable variable",VyxSemanticColors.MUTABLE),new AttributesDescriptor("Symbols//Parameter",VyxSemanticColors.PARAMETER),new AttributesDescriptor("Symbols//Constant",VyxSemanticColors.CONSTANT),new AttributesDescriptor("Symbols//Generic parameter",VyxSemanticColors.GENERIC),new AttributesDescriptor("Symbols//Built-in",VyxSemanticColors.BUILTIN),new AttributesDescriptor("Symbols//Macro",VyxSemanticColors.MACRO)};}
  public ColorDescriptor @NotNull [] getColorDescriptors(){return ColorDescriptor.EMPTY_ARRAY;}
  public @NotNull String getDisplayName(){return "Vyx";}
}
