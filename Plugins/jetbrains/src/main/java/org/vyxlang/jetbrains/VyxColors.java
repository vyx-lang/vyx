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
  public @NotNull String getDemoText(){return "module hello;\n// Documentation\npub fn main()->i32 { let text=\"hello\"; return 42; }\n";}
  public Map<String,TextAttributesKey> getAdditionalHighlightingTagToDescriptorMap(){return null;}
  public AttributesDescriptor @NotNull [] getAttributeDescriptors(){return new AttributesDescriptor[]{
    new AttributesDescriptor("Keyword",VyxHighlighterFactory.KEYWORD),new AttributesDescriptor("Type",VyxHighlighterFactory.TYPE),
    new AttributesDescriptor("Number",VyxHighlighterFactory.NUMBER),new AttributesDescriptor("String",VyxHighlighterFactory.STRING),
    new AttributesDescriptor("Line comment",VyxHighlighterFactory.LINE_COMMENT),new AttributesDescriptor("Block comment",VyxHighlighterFactory.BLOCK_COMMENT),
    new AttributesDescriptor("Operator",VyxHighlighterFactory.OPERATOR),new AttributesDescriptor("Attribute",VyxHighlighterFactory.ATTRIBUTE)};}
  public ColorDescriptor @NotNull [] getColorDescriptors(){return ColorDescriptor.EMPTY_ARRAY;}
  public @NotNull String getDisplayName(){return "Vyx";}
}
