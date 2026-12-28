package org.vyxlang.jetbrains;
import com.intellij.psi.tree.IElementType;

/** Syntax-only role hints for older compilers/pending LSP responses. The parser keeps its original lexical tokens. */
final class VyxHighlightLexer extends VyxLexer {
 static final IElementType FN=type("HL_FUNCTION"),CALL=type("HL_CALL"),VARIABLE=type("HL_VARIABLE"),MUTABLE=type("HL_MUTABLE"),FIELD=type("HL_FIELD"),USER_TYPE=type("HL_USER_TYPE"),MODULE=type("HL_MODULE"),PARAMETER=type("HL_PARAMETER"),BUILTIN=type("HL_BUILTIN"),CONSTANT=type("HL_CONSTANT");
 private static boolean ident(char c){return Character.isUnicodeIdentifierPart(c)||c=='_';}
 @Override public IElementType getTokenType(){
   IElementType base=super.getTokenType();if(base!=IDENT)return base;
   var text=getBufferSequence();int start=getTokenStart(),end=getTokenEnd(),limit=getBufferEnd(),left=start-1,right=end;
   while(left>=0&&Character.isWhitespace(text.charAt(left)))left--;
   while(right<limit&&Character.isWhitespace(text.charAt(right)))right++;
   int cursor=left;while(cursor>=0&&ident(text.charAt(cursor)))cursor--;
   String before=text.subSequence(cursor+1,left+1).toString(),word=text.subSequence(start,end).toString();
   if(before.equals("fn"))return FN;if(before.equals("struct")||before.equals("enum")||before.equals("trait")||before.equals("class")||before.equals("interface")||before.equals("type"))return USER_TYPE;
   if(before.equals("module")||before.equals("use"))return MODULE;if(before.equals("var")||before.equals("mut"))return MUTABLE;if(before.equals("let"))return VARIABLE;if(before.equals("const")||before.equals("static"))return CONSTANT;
   if(right<limit&&text.charAt(right)=='(')return word.equals("print")?BUILTIN:CALL;
   if(left>=0&&text.charAt(left)=='.')return FIELD;
   if(!word.isEmpty()&&Character.isUpperCase(word.charAt(0)))return USER_TYPE;
   if(right<limit&&text.charAt(right)==':'&&(right+1>=limit||text.charAt(right+1)!=':')){
     // Identify a function parameter only inside a bounded enclosing signature.
     int bracket=0;for(int i=start-1;i>=Math.max(0,start-4096);i--){char c=text.charAt(i);if(c==')')bracket++;else if(c=='('){if(bracket==0)return PARAMETER;bracket--;}else if(bracket==0&&(c=='{'||c=='}'||c==';'))break;}return FIELD;
   }
   return VARIABLE;
 }
}
