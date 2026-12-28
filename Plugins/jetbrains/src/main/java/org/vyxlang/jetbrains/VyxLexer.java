package org.vyxlang.jetbrains;
import com.intellij.lexer.LexerBase;
import com.intellij.psi.TokenType;
import com.intellij.psi.tree.IElementType;
import java.util.Set;
import java.util.ArrayDeque;
import org.jetbrains.annotations.NotNull;
public class VyxLexer extends LexerBase {
  static IElementType type(String n){ return new IElementType(n,VyxLanguage.INSTANCE); }
  public static final IElementType KEYWORD=type("KEYWORD"), TYPE=type("TYPE"), IDENT=type("IDENT"),
      NUMBER=type("NUMBER"), STRING=type("STRING"), CHARACTER=type("CHARACTER"), LINE_COMMENT=type("LINE_COMMENT"),
      BLOCK_COMMENT=type("BLOCK_COMMENT"), ATTRIBUTE=type("ATTRIBUTE"), OPERATOR=type("OPERATOR"), PUNCT=type("PUNCT"), LPAREN=type("LPAREN"), RPAREN=type("RPAREN"), LBRACK=type("LBRACK"), RBRACK=type("RBRACK"), LBRACE=type("LBRACE"), RBRACE=type("RBRACE");
  private static final Set<String> KW=Set.of("as","async","await","break","case","class","const","continue","default","defer","derive",
    "else","elif","enum","export","extern","false","fn","for","if","impl","in","interface","let","loop","match","module","move","mut",
    "null","pub","return","static","static_assert","struct","trait","true","type","unsafe","use","var","where","while","yield");
  private static final Set<String> TYPES=Set.of("i8","i16","i32","i64","i128","isize","u8","u16","u32","u64","u128","usize","f16","bf16","tf32","f32","f64","bool","char","void","rawptr","str","String","Self");
  private CharSequence text=""; private int start,end,limit; private IElementType token;
  @Override public void start(@NotNull CharSequence buffer,int startOffset,int endOffset,int initialState){
    text=buffer; start=startOffset;limit=endOffset;locate();
  }
  private char at(int i){return i<limit?text.charAt(i):0;}
  private boolean pair(int i,char a,char b){return at(i)==a&&at(i+1)==b;}
  // Each stack entry is either a string (0) or interpolation brace depth.
  // Preserve nested interpolation, quotes and block comments without recursion.
  private int quoted(int p){
    ArrayDeque<Integer> modes=new ArrayDeque<>();modes.push(0);
    while(p<limit&&!modes.isEmpty()){
      int mode=modes.peek();char c=at(p++);
      if(mode==0){
        if(c=='\\'&&p<limit){p++;continue;}
        if(c=='"'){modes.pop();continue;}
        if(c=='$'&&at(p)=='{'){p++;modes.push(1);}
        continue;
      }
      if(c=='"'){modes.push(0);continue;}
      if(c=='/'&&at(p)=='/'){p++;while(p<limit&&at(p)!='\n'&&at(p)!='\r')p++;continue;}
      if(c=='/'&&at(p)=='*'){p++;int depth=1;while(p<limit&&depth>0){
        if(pair(p,'/','*')){depth++;p+=2;}else if(pair(p,'*','/')){depth--;p+=2;}else p++;}continue;}
      if(c=='\''){int q=charEnd(p);if(q>p)p=q;continue;}
      if(c=='{'){modes.pop();modes.push(mode+1);}
      else if(c=='}'){modes.pop();if(mode>1)modes.push(mode-1);}
    }return p;
  }
  private int charEnd(int p){
    int q=p;
    if(q<limit&&at(q)=='\\'){q+=Math.min(2,limit-q);}
    else if(q<limit){q+=Character.isHighSurrogate(at(q))&&q+1<limit&&Character.isLowSurrogate(at(q+1))?2:1;}
    return at(q)=='\''?q+1:p;
  }
  private void locate(){
    end=start;if(start>=limit){token=null;return;}char c=at(end++);
    if(Character.isWhitespace(c)){
      while(end<limit&&Character.isWhitespace(at(end)))end++;token=TokenType.WHITE_SPACE;return;}
    if(c=='/'&&at(end)=='/'){end++;while(end<limit&&at(end)!='\n'&&at(end)!='\r')end++;token=LINE_COMMENT;return;}
    if(c=='/'&&at(end)=='*'){end++;int depth=1;while(end<limit&&depth>0){
      if(pair(end,'/','*')){depth++;end+=2;}else if(pair(end,'*','/')){depth--;end+=2;}else end++;}token=BLOCK_COMMENT;return;}
    if(c=='"'){end=quoted(end);token=STRING;return;}
    if(c=='\''){
      int p=charEnd(end);if(p>end){end=p;token=CHARACTER;return;}
      token=OPERATOR;return;} // Lifetime apostrophe, not a greedy string.
    if(Character.isUnicodeIdentifierStart(c)||c=='_'){
      while(end<limit&&Character.isUnicodeIdentifierPart(at(end)))end++;
      String word=text.subSequence(start,end).toString();token=KW.contains(word)?KEYWORD:TYPES.contains(word)?TYPE:IDENT;return;}
    if(Character.isDigit(c)){boolean prefixed=c=='0'&&"xXbBoO".indexOf(at(end))>=0;while(end<limit){char x=at(end);if(Character.isLetterOrDigit(x)||x=='_'){end++;}
      else if(x=='.'&&Character.isDigit(at(end+1)))end++;else if(!prefixed&&(x=='+'||x=='-')&&(at(end-1)=='e'||at(end-1)=='E'))end++;else break;}token=NUMBER;return;}
    if(c=='@'){token=ATTRIBUTE;return;}
    if("()[]{};,.:".indexOf(c)>=0){token=switch(c){case '('->LPAREN;case ')'->RPAREN;case '['->LBRACK;case ']'->RBRACK;case '{'->LBRACE;case '}'->RBRACE;default->PUNCT;};return;}
    token="!%&*+-/<=>?^|~".indexOf(c)>=0?OPERATOR:TokenType.BAD_CHARACTER;
  }
  @Override public int getState(){return 0;}
  @Override public IElementType getTokenType(){return token;}
  @Override public int getTokenStart(){return start;}
  @Override public int getTokenEnd(){return end;}
  @Override public void advance(){start=end;locate();}
  @Override public @NotNull CharSequence getBufferSequence(){return text;}
  @Override public int getBufferEnd(){return limit;}
}
