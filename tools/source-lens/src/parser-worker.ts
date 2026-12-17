import { parentPort } from "node:worker_threads";
import * as ts from "typescript";
import { ParseRequest, ParseResult, SourceFact } from "./types";
import { boundedLabel } from "./labels";
import {
  isStructuralLexerLanguage,
  isTreeSitterLanguage,
  languageForPath,
} from "./languages";
export { boundedLabel } from "./labels";

// This is our parser worker. Target modules are parsed as data and never loaded.
const signals = new Set([
  "ipcMain.handle",
  "ipcMain.on",
  "ipcRenderer.invoke",
  "ipcRenderer.send",
  "ipcRenderer.on",
  "contextBridge.exposeInMainWorld",
  "webContents.send",
  "spawn",
  "exec",
  "execFile",
  "spawnSync",
  "execSync",
  "execFileSync",
  "fetch",
  "writeFile",
  "writeFileSync",
  "createWriteStream",
]);

function parse(request: ParseRequest): ParseResult {
  const file = ts.createSourceFile(
    request.path,
    request.source,
    ts.ScriptTarget.Latest,
    false,
  );
  const facts: SourceFact[] = [];
  const callName = (expression: ts.Expression, depth = 0): string => {
    if (depth > 8) return "[computed]";
    if (ts.isIdentifier(expression) || ts.isPrivateIdentifier(expression))
      return expression.text;
    if (ts.isPropertyAccessExpression(expression))
      return `${callName(expression.expression, depth + 1)}.${expression.name.text}`;
    return "[computed]";
  };
  let omittedFacts = 0;
  let nodes = 0;
  let astLimited = false;
  const emit = (node: ts.Node, fact: Omit<SourceFact, "line">) => {
    if (facts.length >= request.maxFacts) {
      omittedFacts++;
      return;
    }
    facts.push({
      line: file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1,
      ...fact,
    });
  };
  const literal = (node: ts.Node | undefined) =>
    node && ts.isStringLiteralLike(node)
      ? boundedLabel(node.text)
      : "[computed]";
  const emitImport = (
    node: ts.Node,
    specifier: ts.Node | undefined,
    fields: Partial<SourceFact> = {},
  ) => {
    const name = literal(specifier);
    const labelAltered = Boolean(
      specifier && ts.isStringLiteralLike(specifier) && name !== specifier.text,
    );
    emit(node, {
      kind: "import",
      name,
      ...(labelAltered ? { labelAltered: true } : {}),
      ...fields,
    });
  };
  const stack: ts.Node[] = [file];
  while (stack.length > 0 && nodes < request.maxAstNodes) {
    const node = stack.pop()!;
    nodes++;
    if (ts.isImportDeclaration(node)) {
      const clause = node.importClause;
      const bindings = clause?.namedBindings;
      const onlyTypes =
        clause?.isTypeOnly === true ||
        (bindings &&
          ts.isNamedImports(bindings) &&
          bindings.elements.length > 0 &&
          bindings.elements.every((e) => e.isTypeOnly) &&
          !clause?.name);
      emitImport(node, node.moduleSpecifier, { typeOnly: Boolean(onlyTypes) });
    } else if (ts.isExportDeclaration(node)) {
      if (node.moduleSpecifier)
        emitImport(node, node.moduleSpecifier, { typeOnly: node.isTypeOnly });
      if (node.exportClause && ts.isNamedExports(node.exportClause)) {
        for (const element of node.exportClause.elements)
          emit(element, {
            kind: "export",
            name: boundedLabel(element.name.text),
            typeOnly: node.isTypeOnly || element.isTypeOnly,
          });
      }
    } else if (
      ts.isImportEqualsDeclaration(node) &&
      ts.isExternalModuleReference(node.moduleReference)
    ) {
      emitImport(node, node.moduleReference.expression, {
        typeOnly: node.isTypeOnly,
      });
    } else if (ts.isCallExpression(node)) {
      const expression = node.expression;
      if (
        expression.kind === ts.SyntaxKind.ImportKeyword ||
        (ts.isIdentifier(expression) && expression.text === "require")
      ) {
        emitImport(node, node.arguments[0], { dynamic: true });
      }
      let call = "";
      if (ts.isIdentifier(expression)) call = expression.text;
      if (ts.isPropertyAccessExpression(expression)) {
        if (ts.isIdentifier(expression.expression))
          call = `${expression.expression.text}.${expression.name.text}`;
        else if (
          expression.name.text === "send" &&
          ts.isPropertyAccessExpression(expression.expression) &&
          expression.expression.name.text === "webContents"
        )
          call = "webContents.send";
        if (!signals.has(call) && signals.has(expression.name.text))
          call = expression.name.text;
      }
      if (signals.has(call)) emit(node, { kind: "signal", name: call });
      if (
        ts.isIdentifier(expression) ||
        ts.isPropertyAccessExpression(expression)
      )
        emit(node, { kind: "call", name: boundedLabel(callName(expression)) });
    }
    if (
      (ts.isFunctionDeclaration(node) ||
        ts.isClassDeclaration(node) ||
        ts.isInterfaceDeclaration(node) ||
        ts.isTypeAliasDeclaration(node) ||
        ts.isEnumDeclaration(node) ||
        ts.isMethodDeclaration(node)) &&
      node.name
    ) {
      emit(node, {
        kind: "declaration",
        name: boundedLabel(
          ts.isIdentifier(node.name) || ts.isPrivateIdentifier(node.name)
            ? node.name.text
            : ts.isStringLiteralLike(node.name)
              ? node.name.text
              : "[computed]",
        ),
        declarationKind: ts.isClassDeclaration(node)
          ? "class"
          : ts.isInterfaceDeclaration(node)
            ? "interface"
            : ts.isTypeAliasDeclaration(node)
              ? "type"
              : ts.isEnumDeclaration(node)
                ? "enum"
                : "function",
      });
    }
    const modifiers = ts.canHaveModifiers(node)
      ? ts.getModifiers(node)
      : undefined;
    if (modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword)) {
      if (
        (ts.isFunctionDeclaration(node) ||
          ts.isClassDeclaration(node) ||
          ts.isInterfaceDeclaration(node) ||
          ts.isTypeAliasDeclaration(node) ||
          ts.isEnumDeclaration(node)) &&
        node.name
      ) {
        emit(node, {
          kind: "export",
          name: boundedLabel(node.name.text),
          typeOnly:
            ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node),
        });
      } else if (ts.isVariableStatement(node)) {
        for (const declaration of node.declarationList.declarations) {
          if (ts.isIdentifier(declaration.name))
            emit(declaration, {
              kind: "export",
              name: boundedLabel(declaration.name.text),
            });
        }
      }
      if (modifiers.some((m) => m.kind === ts.SyntaxKind.DefaultKeyword))
        emit(node, { kind: "export", name: "default" });
    }
    // Bound pending nodes as well as visited nodes (wide inputs can otherwise allocate freely).
    ts.forEachChild(node, (child) => {
      if (stack.length + nodes < request.maxAstNodes) stack.push(child);
      else astLimited = true;
    });
  }
  const parseErrors =
    (file as ts.SourceFile & { parseDiagnostics?: readonly unknown[] })
      .parseDiagnostics?.length ?? 0;
  return {
    facts,
    parseErrors,
    omittedFacts,
    astLimited: astLimited || stack.length > 0,
    astNodes: nodes,
  };
}

parentPort?.on("message", async (request: ParseRequest) => {
  try {
    const language = request.language ?? languageForPath(request.path);
    let result: ParseResult;
    if (isTreeSitterLanguage(language)) {
      result = await (
        await import("./native-parser.js")
      ).parseNative({
        ...request,
        language,
      });
    } else if (isStructuralLexerLanguage(language)) {
      result = (await import("./structural-parser.js")).parseStructural({
        ...request,
        language,
      });
    } else {
      const lexical = parse(request);
      const coreFacts = lexical.facts.filter(
        (fact) => fact.kind !== "declaration" && fact.kind !== "call",
      );
      const application = (await import("./rea-analysis.js")).analyzeRea({
        ...request,
        maxFacts: Math.max(0, request.maxFacts - coreFacts.length),
      });
      const applicationFacts: SourceFact[] = [];
      const keyFor = (fact: SourceFact) =>
        `${fact.kind}\0${fact.line}\0${fact.name}`;
      const matches = new Map<string, { offsets: number[]; next: number }>();
      coreFacts.forEach((fact, offset) => {
        const key = keyFor(fact);
        const match = matches.get(key) ?? { offsets: [], next: 0 };
        match.offsets.push(offset);
        matches.set(key, match);
      });
      for (const fact of application.facts) {
        const match = matches.get(keyFor(fact));
        const index = match && match.offsets[match.next++];
        if (index !== undefined) {
          coreFacts[index] = {
            ...coreFacts[index],
            ...fact,
            ...(coreFacts[index].typeOnly ? { typeOnly: true } : {}),
            ...(coreFacts[index].dynamic || fact.dynamic
              ? { dynamic: true }
              : {}),
            ...(coreFacts[index].labelAltered || fact.labelAltered
              ? { labelAltered: true }
              : {}),
          };
        } else applicationFacts.push(fact);
      }
      // Keep established dependency/export evidence, then rich application evidence,
      // then generic declarations/calls within the one shared fact allowance.
      const ordered = [
        ...coreFacts,
        ...applicationFacts,
        ...lexical.facts.filter(
          (fact) => fact.kind === "declaration" || fact.kind === "call",
        ),
      ];
      const facts = ordered.slice(0, request.maxFacts);
      result = {
        ...lexical,
        facts,
        omittedFacts:
          lexical.omittedFacts +
          application.applicationAnalysis.omittedFindings +
          ordered.length -
          facts.length,
        applicationAnalysis: application.applicationAnalysis,
      };
    }
    parentPort?.postMessage({ result });
  } catch {
    parentPort?.postMessage({
      error: "Parser failed within its resource boundary.",
    });
  }
});
