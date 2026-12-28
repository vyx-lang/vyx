package org.vyxlang.jetbrains;
import com.intellij.openapi.editor.DefaultLanguageHighlighterColors;
import com.intellij.openapi.editor.colors.TextAttributesKey;
import java.util.List;
import java.util.Map;

/** Standard LSP semantic legend and theme-aware mapping shared by both IDE clients. */
public final class VyxSemanticColors {
 public static final List<String> TYPES=List.of("namespace","type","class","enum","interface","struct","typeParameter","parameter","variable","property","enumMember","event","function","method","macro","keyword","modifier","comment","string","number","regexp","operator","decorator","functionCall","mutable");
 public static final List<String> MODIFIERS=List.of("declaration","definition","readonly","static","deprecated","abstract","async","modification","documentation","defaultLibrary","functionCall","mutable");
 private static TextAttributesKey key(String id,TextAttributesKey base){return TextAttributesKey.createTextAttributesKey("VYX_"+id,base);}
 public static final TextAttributesKey MODULE=key("MODULE",DefaultLanguageHighlighterColors.CLASS_REFERENCE), TYPE=key("USER_TYPE",DefaultLanguageHighlighterColors.CLASS_NAME), FIELD=key("FIELD",DefaultLanguageHighlighterColors.INSTANCE_FIELD), FUNCTION=key("FUNCTION",DefaultLanguageHighlighterColors.FUNCTION_DECLARATION), CALL=key("CALL",DefaultLanguageHighlighterColors.FUNCTION_CALL), VARIABLE=key("VARIABLE",DefaultLanguageHighlighterColors.LOCAL_VARIABLE), MUTABLE=key("MUTABLE",DefaultLanguageHighlighterColors.REASSIGNED_LOCAL_VARIABLE), PARAMETER=key("PARAMETER",DefaultLanguageHighlighterColors.PARAMETER), CONSTANT=key("CONSTANT",DefaultLanguageHighlighterColors.CONSTANT), GENERIC=key("GENERIC",DefaultLanguageHighlighterColors.CLASS_REFERENCE), BUILTIN=key("BUILTIN",DefaultLanguageHighlighterColors.PREDEFINED_SYMBOL), MACRO=key("MACRO",DefaultLanguageHighlighterColors.METADATA);
 public static TextAttributesKey forToken(String token,List<String> mods){
   boolean declaration=mods.contains("declaration")||mods.contains("definition");
   return switch(token){
     case "namespace"->MODULE;
     case "type","class","enum","interface","struct"->TYPE;
     case "typeParameter"->GENERIC;
     case "parameter"->PARAMETER;
     case "property"->FIELD;
     case "enumMember"->CONSTANT;
     case "variable"->mods.contains("readonly")?CONSTANT:mods.contains("mutable")||mods.contains("modification")?MUTABLE:VARIABLE;
     case "mutable"->MUTABLE;
     case "functionCall"->CALL;
     case "function","method"-> mods.contains("defaultLibrary")?BUILTIN: declaration?FUNCTION:CALL;
     case "event","macro","decorator"->MACRO;
     case "keyword","modifier"->VyxHighlighterFactory.KEYWORD;
     case "comment"->VyxHighlighterFactory.LINE_COMMENT;
     case "string","regexp"->VyxHighlighterFactory.STRING;
     case "number"->VyxHighlighterFactory.NUMBER;
     case "operator"->VyxHighlighterFactory.OPERATOR;
     default->null;
   };
 }
 public static Map<String,TextAttributesKey> demoTags(){return Map.ofEntries(Map.entry("module",MODULE),Map.entry("type",TYPE),Map.entry("field",FIELD),Map.entry("fn",FUNCTION),Map.entry("call",CALL),Map.entry("var",VARIABLE),Map.entry("mut",MUTABLE),Map.entry("param",PARAMETER),Map.entry("const",CONSTANT),Map.entry("generic",GENERIC),Map.entry("builtin",BUILTIN),Map.entry("macro",MACRO));}
}
