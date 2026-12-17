import { boundedLabel } from "./labels";
import {
  ParseRequest,
  ParseResult,
  SourceFact,
  StructuralLexerLanguage,
} from "./types";

/**
 * Bounded, zero-execution, comment/string-aware structural scanner for obscure,
 * low-level IR, HDL, mainframe, smart-contract and esoteric languages that do
 * not yet have a license-verified ABI-15 WASM grammar in this bundle.
 *
 * Comments and string literals are blanked (preserving line breaks) before
 * pattern matching so decoys inside comments/strings never become facts.
 */

interface CommentSyntax {
  line?: string[];
  block?: [string, string][];
  strings?: string[];
  nestedBlock?: boolean;
  cobolFixed?: boolean;
  forthParen?: boolean;
}

const SYNTAX: Record<StructuralLexerLanguage, CommentSyntax> = {
  llvm: { line: [";"], strings: ['"'] },
  wat: {
    line: [";;"],
    block: [["(;", ";)"]],
    nestedBlock: true,
    strings: ['"'],
  },
  cobol: { line: ["*>"], cobolFixed: true, strings: ['"', "'"] },
  verilog: { line: ["//"], block: [["/*", "*/"]], strings: ['"'] },
  vhdl: { line: ["--"], block: [["/*", "*/"]], strings: ['"'] },
  forth: { line: ["\\ "], forthParen: true, strings: ['"'] },
  prolog: { line: ["%"], block: [["/*", "*/"]], strings: ['"', "'"] },
  pascal: {
    line: ["//"],
    block: [
      ["{", "}"],
      ["(*", "*)"],
    ],
    strings: ["'"],
  },
  move: { line: ["//"], block: [["/*", "*/"]], strings: ['"'] },
  cairo: { line: ["//"], strings: ['"', "'"] },
  vyper: {
    line: ["#"],
    block: [
      ['"""', '"""'],
      ["'''", "'''"],
    ],
    strings: ['"', "'"],
  },
  wgsl: { line: ["//"], block: [["/*", "*/"]], nestedBlock: true, strings: [] },
  odin: {
    line: ["//"],
    block: [["/*", "*/"]],
    nestedBlock: true,
    strings: ['"', "`"],
  },
  fsharp: {
    line: ["//"],
    block: [["(*", "*)"]],
    nestedBlock: true,
    strings: ['"'],
  },
  clojure: { line: [";"], strings: ['"'] },
  brainfuck: {},
};

/**
 * Blank comments and replace string interiors with spaces while preserving
 * exact line boundaries and optionally capturing string literals for imports.
 */
function stripCommentsAndStrings(
  source: string,
  syntax: CommentSyntax,
  maxSteps: number,
): { code: string; rawLines: string[]; limited: boolean; steps: number } {
  const rawLines = source.split("\n");
  if (syntax.cobolFixed) {
    const out: string[] = [];
    let steps = 0;
    for (const line of rawLines) {
      if (++steps > maxSteps)
        return { code: out.join("\n"), rawLines, limited: true, steps };
      // COBOL fixed-format column 7 '*' or '/' is a comment; free-format '*>' too.
      if (line.length >= 7 && (line[6] === "*" || line[6] === "/")) {
        out.push("");
      } else {
        const idx = line.indexOf("*>");
        out.push(idx >= 0 ? line.slice(0, idx) : line);
      }
    }
    return { code: out.join("\n"), rawLines, limited: false, steps };
  }

  const chars = new Array<string>(source.length);
  const lines = syntax.line ?? [];
  const blocks = syntax.block ?? [];
  const strings = syntax.strings ?? [];
  let i = 0;
  let steps = 0;
  let limited = false;
  const maxChars = Math.min(source.length, Math.max(maxSteps * 8, 4096));

  while (i < source.length) {
    if (i >= maxChars) {
      limited = true;
      break;
    }
    steps++;
    const ch = source[i];
    if (ch === "\n") {
      chars[i++] = "\n";
      continue;
    }

    // Forth stack/comment `( ... )` preceded by whitespace or start of line
    if (
      syntax.forthParen &&
      ch === "(" &&
      (i === 0 || /\s/.test(source[i - 1])) &&
      i + 1 < source.length &&
      /\s/.test(source[i + 1])
    ) {
      chars[i++] = " ";
      while (i < source.length && source[i] !== ")") {
        chars[i] = source[i] === "\n" ? "\n" : " ";
        i++;
      }
      if (i < source.length) chars[i++] = " ";
      continue;
    }

    // Block comments
    let matchedBlock: [string, string] | undefined;
    for (const pair of blocks) {
      if (source.startsWith(pair[0], i)) {
        matchedBlock = pair;
        break;
      }
    }
    if (matchedBlock) {
      const [open, close] = matchedBlock;
      let depth = 1;
      for (let k = 0; k < open.length && i < source.length; k++)
        chars[i++] = " ";
      while (i < source.length && depth > 0) {
        if (syntax.nestedBlock && source.startsWith(open, i)) {
          depth++;
          for (let k = 0; k < open.length && i < source.length; k++)
            chars[i++] = " ";
        } else if (source.startsWith(close, i)) {
          depth--;
          for (let k = 0; k < close.length && i < source.length; k++)
            chars[i++] = " ";
        } else {
          chars[i] = source[i] === "\n" ? "\n" : " ";
          i++;
        }
      }
      continue;
    }

    // Line comments
    const matchedLine = lines.find((prefix) => source.startsWith(prefix, i));
    if (matchedLine) {
      while (i < source.length && source[i] !== "\n") {
        chars[i++] = " ";
      }
      continue;
    }

    // String literals: keep delimiter markers with spaces inside unless short path-like literal?
    // Wait: we keep quote delimiters and strip code-like content inside by keeping original in rawLines
    // while blanking string bodies in `code` so decoys inside strings never fire!
    if (strings.includes(ch)) {
      const quote = ch;
      chars[i++] = quote;
      while (i < source.length) {
        const c = source[i];
        if (c === "\\" && quote !== "`" && i + 1 < source.length) {
          chars[i++] = " ";
          chars[i] = source[i] === "\n" ? "\n" : " ";
          i++;
          continue;
        }
        if (c === quote) {
          chars[i++] = quote;
          break;
        }
        chars[i] = c === "\n" ? "\n" : " ";
        i++;
      }
      continue;
    }

    chars[i++] = ch;
  }

  return {
    code: chars.slice(0, i).join(""),
    rawLines,
    limited,
    steps,
  };
}

function unquoteFromRaw(
  rawLine: string,
  matchIndex: number,
): string | undefined {
  const slice = rawLine.slice(matchIndex);
  const m = /["']([^"'\r\n]{1,512})["']/.exec(slice);
  return m?.[1];
}

export function parseStructural(
  request: ParseRequest & { language: StructuralLexerLanguage },
): ParseResult {
  const language = request.language;
  const facts: SourceFact[] = [];
  let omittedFacts = 0;
  let parseErrors = 0;
  let astNodes = 0;
  let astLimited = false;

  const expired = () =>
    request.analysisDeadline !== undefined &&
    Date.now() >= request.analysisDeadline;

  const emit = (line: number, fact: Omit<SourceFact, "line">) => {
    const cleanName = boundedLabel(fact.name);
    if (!cleanName) return;
    if (facts.length >= request.maxFacts) {
      omittedFacts++;
      return;
    }
    facts.push({
      line,
      ...fact,
      name: cleanName,
      ...(cleanName !== fact.name ? { labelAltered: true } : {}),
    });
  };

  if (language === "brainfuck") {
    let depth = 0;
    let maxDepth = 0;
    let ops = 0;
    let ioReads = 0;
    let ioWrites = 0;
    let line = 1;
    for (let i = 0; i < request.source.length; i++) {
      if (astNodes >= request.maxAstNodes || expired()) {
        astLimited = true;
        break;
      }
      astNodes++;
      const ch = request.source[i];
      if (ch === "\n") {
        line++;
        continue;
      }
      if ("+-<>.,[]".includes(ch)) ops++;
      if (ch === "[") {
        depth++;
        if (depth > maxDepth) maxDepth = depth;
      } else if (ch === "]") {
        depth--;
        if (depth < 0) {
          parseErrors++;
          depth = 0;
        }
      } else if (ch === ",") {
        ioReads++;
      } else if (ch === ".") {
        ioWrites++;
      }
    }
    if (depth > 0) parseErrors += depth;
    emit(1, {
      kind: "signal",
      name: "brainfuck.topology",
      metadata: { ops, maxLoopDepth: maxDepth, ioReads, ioWrites, lines: line },
    });
    return { facts, parseErrors, omittedFacts, astLimited, astNodes };
  }

  const stripped = stripCommentsAndStrings(
    request.source,
    SYNTAX[language],
    request.maxAstNodes,
  );
  astLimited ||= stripped.limited;
  const lines = stripped.code.split("\n");

  // Track basic delimiter balance for Lisp/WAT languages
  let parenDepth = 0;

  for (let idx = 0; idx < lines.length; idx++) {
    if (astNodes >= request.maxAstNodes || expired()) {
      astLimited = true;
      break;
    }
    const lineNum = idx + 1;
    const line = lines[idx];
    const raw = stripped.rawLines[idx] ?? "";
    astNodes += Math.max(1, Math.ceil(line.length / 8));

    if (language === "wat" || language === "clojure") {
      for (const ch of line) {
        if (ch === "(") parenDepth++;
        else if (ch === ")") {
          parenDepth--;
          if (parenDepth < 0) {
            parseErrors++;
            parenDepth = 0;
          }
        }
      }
    }

    if (language === "llvm") {
      let m: RegExpExecArray | null;
      if ((m = /^\s*define\b[^@]*@([A-Za-z0-9_.$"-]+)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1].replace(/^"|"$/g, ""),
          declarationKind: "function",
        });
      } else if ((m = /^\s*declare\b[^@]*@([A-Za-z0-9_.$"-]+)/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1].replace(/^"|"$/g, ""),
          dependencyKind: "extern",
        });
      } else if ((m = /^\s*@([A-Za-z0-9_.$"-]+)\s*=/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1].replace(/^"|"$/g, ""),
          declarationKind: "global",
        });
      }
      const callRe =
        /\b(?:tail\s+|musttail\s+)?(?:call|invoke)\b[^@]*@([A-Za-z0-9_.$"-]+)/g;
      while ((m = callRe.exec(line))) {
        emit(lineNum, { kind: "call", name: m[1].replace(/^"|"$/g, "") });
      }
      if (/\b(?:asm\s+sideeffect|llvm\.trap|llvm\.debugtrap)\b/.test(line)) {
        emit(lineNum, { kind: "signal", name: "llvm.inline_asm_or_trap" });
      }
    } else if (language === "wat") {
      let m: RegExpExecArray | null;
      if ((m = /\(\s*module\b(?:\s+\$([A-Za-z0-9_.$+-]+))?/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1] ?? "module",
          declarationKind: "module",
        });
      }
      if ((m = /\(\s*import\b/.exec(line))) {
        const mod = unquoteFromRaw(raw, m.index) ?? "[computed]";
        emit(lineNum, {
          kind: "import",
          name: mod,
          dependencyKind: "import",
        });
      }
      if ((m = /\(\s*export\b/.exec(line))) {
        const exp = unquoteFromRaw(raw, m.index) ?? "[computed]";
        emit(lineNum, { kind: "export", name: exp });
      }
      if ((m = /\(\s*func\s+\$([A-Za-z0-9_.$+-]+)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "function",
        });
      }
      const callRe = /\bcall(?:_indirect)?\s+\$([A-Za-z0-9_.$+-]+)/g;
      while ((m = callRe.exec(line))) {
        emit(lineNum, { kind: "call", name: m[1] });
      }
      if (/\b(?:memory\.grow|call_indirect)\b/.test(line)) {
        emit(lineNum, { kind: "signal", name: "wat.dynamic_or_memory" });
      }
    } else if (language === "cobol") {
      let m: RegExpExecArray | null;
      if ((m = /\bPROGRAM-ID\.\s+([A-Za-z0-9_-]+)/i.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "program",
        });
      }
      if ((m = /\bCOPY\s+([A-Za-z0-9_.-]+)/i.exec(line))) {
        const lit = unquoteFromRaw(raw, m.index) ?? m[1].replace(/\.$/, "");
        emit(lineNum, {
          kind: "import",
          name: lit,
          dependencyKind: "copy",
        });
      }
      if ((m = /\bCALL\b/i.exec(line))) {
        const lit = unquoteFromRaw(raw, m.index);
        emit(lineNum, {
          kind: "call",
          name: lit ?? "[computed]",
          ...(lit ? {} : { dynamic: true }),
        });
      }
      if ((m = /\bPERFORM\s+([A-Za-z][A-Za-z0-9_-]*)/i.exec(line))) {
        if (!/^(?:UNTIL|VARYING|TIMES|WITH|THROUGH|THRU)$/i.test(m[1]))
          emit(lineNum, { kind: "call", name: m[1] });
      }
      if ((m = /^\s*([A-Za-z][A-Za-z0-9_-]*)\s+SECTION\./i.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "section",
        });
      }
    } else if (language === "verilog") {
      let m: RegExpExecArray | null;
      if ((m = /`include\b/.exec(line))) {
        const inc = unquoteFromRaw(raw, m.index) ?? "[computed]";
        emit(lineNum, {
          kind: "import",
          name: inc,
          dependencyKind: "include",
          includeStyle: "quoted",
        });
      }
      if ((m = /\bimport\s+([A-Za-z_][A-Za-z0-9_:$*]*)\s*;/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "import",
        });
      }
      if (
        (m =
          /\b(module|interface|package|class|program)\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1],
        });
      }
      if (
        (m =
          /\b(function|task)\s+(?:automatic\s+|static\s+)?(?:[A-Za-z0-9_\[\]:\s]+\s+)?([A-Za-z_][A-Za-z0-9_$]*)\s*\(/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1],
        });
      }
    } else if (language === "vhdl") {
      let m: RegExpExecArray | null;
      if ((m = /\blibrary\s+([A-Za-z_][A-Za-z0-9_]*)\s*;/i.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "use",
        });
      }
      if ((m = /\buse\s+([A-Za-z_][A-Za-z0-9_.]*)\s*;/i.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "use",
        });
      }
      if (
        (m =
          /\b(entity|package|component|procedure|function)\s+([A-Za-z_][A-Za-z0-9_]*)\b/i.exec(
            line,
          ))
      ) {
        if (!/^\s*end\b/i.test(line)) {
          emit(lineNum, {
            kind: "declaration",
            name: m[2],
            declarationKind: m[1].toLowerCase(),
          });
        }
      }
      if (
        (m =
          /\barchitecture\s+([A-Za-z_][A-Za-z0-9_]*)\s+of\s+([A-Za-z_][A-Za-z0-9_]*)/i.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: `${m[2]}.${m[1]}`,
          declarationKind: "architecture",
        });
      }
    } else if (language === "forth") {
      let m: RegExpExecArray | null;
      if (
        (m = /^\s*(?:include|require|needs)\s+(\S+)/i.exec(raw)) &&
        !/^\s*\\/.test(raw)
      ) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "include",
          includeStyle: "quoted",
        });
      }
      const defRe = /(?:^|\s):\s+([^\s]+)/g;
      while ((m = defRe.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "word",
        });
      }
    } else if (language === "prolog") {
      let m: RegExpExecArray | null;
      if ((m = /:-\s*module\(\s*([a-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "module",
        });
      }
      if (
        (m = /:-\s*(?:use_module|ensure_loaded|consult)\(\s*([^),]+)/.exec(
          raw,
        )) &&
        !raw.trimStart().startsWith("%")
      ) {
        emit(lineNum, {
          kind: "import",
          name: m[1].trim().replace(/^['"]|['"]$/g, ""),
          dependencyKind: "module",
        });
      }
      if (
        (m = /^([a-z][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s*(?::-|\.)/.exec(line))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "predicate",
        });
      }
    } else if (language === "pascal") {
      let m: RegExpExecArray | null;
      if ((m = /^\s*(program|unit)\s+([A-Za-z_][A-Za-z0-9_.]*)/i.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1].toLowerCase(),
        });
      }
      if ((m = /^\s*uses\s+([^;]+);/i.exec(line))) {
        for (const item of m[1].split(",")) {
          const clean = item.trim().split(/\s+/)[0];
          if (clean)
            emit(lineNum, {
              kind: "import",
              name: clean,
              dependencyKind: "use",
            });
        }
      }
      if (
        (m =
          /\b(procedure|function|constructor|destructor)\s+([A-Za-z_][A-Za-z0-9_.]*)/i.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1].toLowerCase(),
        });
      }
    } else if (language === "move") {
      let m: RegExpExecArray | null;
      if ((m = /\bmodule\s+([A-Za-z0-9_]+::[A-Za-z0-9_]+)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "module",
        });
      }
      if ((m = /\buse\s+([A-Za-z0-9_:]+)/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "use",
        });
      }
      if ((m = /\bfun\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "function",
        });
      }
      if ((m = /\bstruct\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "struct",
        });
      }
      if (/\b(?:public\s+)?entry\s+fun\b/.test(line)) {
        emit(lineNum, { kind: "signal", name: "move.entry_function" });
      }
    } else if (language === "cairo") {
      let m: RegExpExecArray | null;
      if ((m = /\bmod\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "module",
        });
      }
      if ((m = /\buse\s+([A-Za-z0-9_:]+)/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "use",
        });
      }
      if (
        (m = /\b(fn|struct|enum|trait|impl)\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(
          line,
        ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1] === "fn" ? "function" : m[1],
        });
      }
      if ((m = /#\[([A-Za-z0-9_:]+)\]/.exec(line))) {
        emit(lineNum, { kind: "signal", name: `#[${m[1]}]` });
      }
    } else if (language === "vyper") {
      let m: RegExpExecArray | null;
      if (
        (m = /^\s*from\s+([A-Za-z0-9_.]+)\s+import\s+([A-Za-z0-9_*, ]+)/.exec(
          line,
        ))
      ) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "from",
        });
      } else if ((m = /^\s*import\s+([A-Za-z0-9_.]+)/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "import",
        });
      }
      if ((m = /^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "function",
        });
      }
      if (
        (m =
          /^\s*(interface|struct|event|flag)\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1],
        });
      }
      if ((m = /^\s*@([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, { kind: "signal", name: `@${m[1]}` });
      }
      if (/\b(?:raw_call|create_minimal_proxy_to|selfdestruct)\b/.test(line)) {
        emit(lineNum, { kind: "signal", name: "vyper.low_level_call" });
      }
    } else if (language === "wgsl") {
      let m: RegExpExecArray | null;
      if ((m = /\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "function",
        });
      }
      if ((m = /\bstruct\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "struct",
        });
      }
      if ((m = /@(compute|vertex|fragment)\b/.exec(line))) {
        emit(lineNum, { kind: "signal", name: `@${m[1]}` });
      }
    } else if (language === "odin") {
      let m: RegExpExecArray | null;
      if ((m = /^\s*package\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "package",
        });
      }
      if ((m = /^\s*import\b/.exec(line))) {
        const target = unquoteFromRaw(raw, m.index);
        if (target)
          emit(lineNum, {
            kind: "import",
            name: target,
            dependencyKind: "import",
          });
      }
      if (
        (m =
          /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*::\s*(proc|struct|enum|union|bit_set)\b/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: m[2] === "proc" ? "function" : m[2],
        });
      }
    } else if (language === "fsharp") {
      let m: RegExpExecArray | null;
      if (
        (m = /^\s*(module|namespace)\s+([A-Za-z_][A-Za-z0-9_.]*)/.exec(line))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1],
        });
      }
      if ((m = /^\s*open\s+(?:type\s+)?([A-Za-z_][A-Za-z0-9_.]*)/.exec(line))) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "use",
        });
      }
      if (
        (m =
          /^\s*let\s+(?:rec\s+|inline\s+|private\s+|internal\s+)?([A-Za-z_][A-Za-z0-9_']*)/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "function",
        });
      }
      if ((m = /^\s*type\s+([A-Za-z_][A-Za-z0-9_']*)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "type",
        });
      }
    } else if (language === "clojure") {
      let m: RegExpExecArray | null;
      if ((m = /\(\s*ns\s+([A-Za-z0-9_.*+-]+)/.exec(line))) {
        emit(lineNum, {
          kind: "declaration",
          name: m[1],
          declarationKind: "namespace",
        });
      }
      if (
        (m = /(?::require|:use|:import)\s+\[?\s*([A-Za-z0-9_.*+-]+)/.exec(line))
      ) {
        emit(lineNum, {
          kind: "import",
          name: m[1],
          dependencyKind: "require",
        });
      }
      if (
        (m =
          /\(\s*(defn-?|defmacro|defprotocol|defrecord|deftype|defmulti|defmethod)\s+([A-Za-z0-9_.*+!?-]+)/.exec(
            line,
          ))
      ) {
        emit(lineNum, {
          kind: "declaration",
          name: m[2],
          declarationKind: m[1].startsWith("defn")
            ? "function"
            : m[1] === "defmacro"
              ? "macro"
              : "type",
        });
      }
    }
  }

  if ((language === "wat" || language === "clojure") && parenDepth > 0) {
    parseErrors += parenDepth;
  }

  return { facts, parseErrors, omittedFacts, astLimited, astNodes };
}
