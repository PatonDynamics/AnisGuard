/* Adapted from decomp.anything, Copyright (c) 2026 Sam Wolfs. MIT, see LICENSE.txt. */
(() => {
  "use strict";
  const RC_C =
    /(\/\/[^\n]*|\/\*[\s\S]*?\*\/)|(L?"(?:\\.|[^"\\])*"|L?'(?:\\.|[^'\\])*')|\b(0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b|\b(if|else|while|for|do|return|switch|case|default|break|continue|goto|sizeof|struct|union|enum|typedef|const|static|extern|volatile|try|catch|throw|new|delete|this|true|false|NULL)\b|\b(void|char|short|int|long|float|double|bool|unsigned|signed|undefined\d*|u?int\d*_t|uint|ulong|ushort|uchar|byte|word|dword|qword|wchar_t|size_t|code|longlong|ulonglong|float\d*|wint_t)\b|\b([A-Za-z_][\w:]*)(?=\s*\()|\b((?:FUN|DAT|PTR|LAB|s|u)_[0-9a-fA-F]{4,})\b/g;
  function highlight(source) {
    const fragment = document.createDocumentFragment();
    const text = String(source);
    let previous = 0;
    RC_C.lastIndex = 0;
    for (const match of text.matchAll(RC_C)) {
      const [token, comment, string, number, keyword, type, functionName] =
        match;
      fragment.append(text.slice(previous, match.index));
      const span = document.createElement("span");
      span.className = comment
        ? "cm"
        : string
          ? "st"
          : number
            ? "nu"
            : keyword
              ? "kw"
              : type
                ? "ty"
                : functionName
                  ? "fn"
                  : "nu";
      span.textContent = token;
      fragment.append(span);
      previous = match.index + token.length;
    }
    fragment.append(text.slice(previous));
    return fragment;
  }
  window.AnisGuardLensCode = { highlight };
})();
