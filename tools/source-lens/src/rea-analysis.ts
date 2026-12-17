import * as t from "@babel/types";
import { parseJavaScriptSource } from "./vendor/rea/src/domain/javascript/javascriptSourceParser.js";
import { analyzeParsedJavaScriptStaticSourceSteps } from "./vendor/rea/src/domain/javascript/javascriptStaticAnalysis.js";
import { classifyParsedJavaScriptOpenReceiversSteps } from "./vendor/rea/src/domain/javascript/javascriptSemanticAnalysis.js";
import type {
  JavaScriptStaticAnalysis,
  JavaScriptSourceRange,
} from "./vendor/rea/src/domain/javascript/javascriptStaticAnalysisTypes.js";
import type { ApplicationAnalysis, ParseRequest, SourceFact } from "./types.js";

export const REA_PIN = "e55ef7213515ba204c3d88a4487b4ee6a2773b06";

export interface ReaAnalysisResult {
  facts: SourceFact[];
  applicationAnalysis: ApplicationAnalysis;
}

// Only this explicit projection crosses the worker boundary. REA's complete
// internal records also contain source expressions and inline map bodies.
function label(value: string): { value: string; changed: boolean } {
  const original = value;
  if (/^data:/i.test(value)) value = "[inline-data]";
  else if (/^[a-z][a-z0-9+.-]*:\/\//i.test(value) || value.startsWith("//")) {
    try {
      const url = new URL(value.startsWith("//") ? `https:${value}` : value);
      value = `${url.protocol}//${url.host}${url.pathname}`;
    } catch {
      value = "[invalid-url]";
    }
  }
  value = value.replace(/\p{Cc}/gu, "?").slice(0, 160);
  return { value, changed: value !== original };
}

function pathLabel(value: string): string {
  if (/^data:/i.test(value)) return "[inline-data]";
  return label(value.split(/[?#]/, 1)[0]).value;
}

function expired(request: ParseRequest): boolean {
  return (
    request.analysisDeadline !== undefined &&
    Date.now() >= request.analysisDeadline
  );
}

// Count syntax nodes before entering the upstream multi-pass analyzer. Its
// cooperative yields count batches, so they cannot enforce an AST-node limit.
function withinAstLimit(root: t.Node, request: ParseRequest): boolean {
  const pending: t.Node[] = [root];
  let visited = 0;
  while (pending.length) {
    if (
      ++visited > request.maxAstNodes ||
      (visited % 256 === 0 && expired(request))
    )
      return false;
    const node = pending.pop()!;
    for (const key of t.VISITOR_KEYS[node.type] ?? []) {
      const child: unknown = Reflect.get(node, key);
      if (t.isNode(child)) {
        if (visited + pending.length >= request.maxAstNodes) return false;
        pending.push(child);
      } else if (Array.isArray(child)) {
        for (const item of child) {
          if (!t.isNode(item)) continue;
          if (visited + pending.length >= request.maxAstNodes) return false;
          pending.push(item);
        }
      }
    }
  }
  return !expired(request);
}

export function analyzeRea(request: ParseRequest): ReaAnalysisResult {
  const applicationAnalysis: ApplicationAnalysis = {
    engine: "rea-static",
    pin: REA_PIN,
    status: "complete",
    inspectedSteps: 0,
    parseErrors: 0,
    omittedFindings: 0,
    limitations: [
      "Static syntax and lexical identity do not prove runtime activation or IPC delivery.",
      "Only named source facts are returned; source expressions, map contents and stored values are withheld.",
      "Generator steps are cooperative batches, not AST nodes; the worker bounds uninterrupted phases.",
    ],
  };
  const result: ReaAnalysisResult = { facts: [], applicationAnalysis };
  const limited = (reason: string) => {
    applicationAnalysis.status = "limited";
    applicationAnalysis.limitations.push(
      reason,
      "Findings from uncompleted analysis are unobserved and uncounted.",
    );
    return result;
  };
  if (expired(request))
    return limited("The host deadline elapsed before REA source parsing.");
  const parsed = parseJavaScriptSource(request.source, request.path);
  if (parsed === null) {
    applicationAnalysis.status = "failed";
    applicationAnalysis.parseErrors = 1;
    applicationAnalysis.limitations.push(
      "REA could not parse the source; empty findings do not establish absence.",
    );
    return result;
  }
  applicationAnalysis.parseErrors = parsed.errors.length;
  if (!withinAstLimit(parsed, request))
    return limited(
      "The syntax-node allowance or host deadline prevented REA analysis.",
    );

  // The upstream traversal yields every 1,024 nodes. Multiple binding, identity,
  // receiver and static passes are expected; this is a separate work allowance.
  const stepLimit = Math.max(16, Math.ceil(request.maxAstNodes / 1024) * 16);
  const complete = <Value>(
    steps: Generator<void, Value>,
  ): { done: true; value: Value } | { done: false; reason: string } => {
    for (;;) {
      if (expired(request) || applicationAnalysis.inspectedSteps >= stepLimit) {
        steps.return(undefined as never);
        return {
          done: false,
          reason:
            "REA reached the cooperative step allowance or host deadline.",
        };
      }
      applicationAnalysis.inspectedSteps++;
      const step = steps.next();
      if (expired(request)) {
        steps.return(undefined as never);
        return {
          done: false,
          reason:
            "The host deadline elapsed during an uninterrupted REA analysis phase.",
        };
      }
      if (step.done) return { done: true, value: step.value };
    }
  };
  const receivers = complete(
    classifyParsedJavaScriptOpenReceiversSteps(parsed),
  );
  if (!receivers.done) return limited(receivers.reason);
  const extracted = complete(
    analyzeParsedJavaScriptStaticSourceSteps(
      request.source,
      parsed,
      receivers.value,
    ),
  );
  if (!extracted.done) return limited(extracted.reason);
  const analysis: JavaScriptStaticAnalysis = extracted.value;
  applicationAnalysis.status = analysis.parse_status;
  applicationAnalysis.parseErrors = analysis.parse_error_count;
  applicationAnalysis.limitations.push(
    ...analysis.limitations.slice(0, 8).map((value) => label(value).value),
  );

  const emit = (
    location: JavaScriptSourceRange,
    fact: Omit<SourceFact, "line">,
  ) => {
    if (result.facts.length >= request.maxFacts || expired(request)) {
      applicationAnalysis.omittedFindings++;
      return;
    }
    const name = label(fact.name);
    const value =
      fact.value === undefined ? undefined : label(fact.value).value;
    const mechanism =
      fact.mechanism === undefined ? undefined : label(fact.mechanism).value;
    result.facts.push({
      line: location.start.line,
      ...fact,
      name: name.value,
      ...(value === undefined ? {} : { value }),
      ...(mechanism === undefined ? {} : { mechanism }),
      ...(name.changed ? { labelAltered: true } : {}),
    });
  };
  const moduleMetadata = (
    moduleKey: string | null,
  ): SourceFact["metadata"] => ({
    moduleKey: moduleKey === null ? null : label(moduleKey).value,
  });

  for (const reference of analysis.references)
    emit(reference.location, {
      kind: "import",
      category: "module-reference",
      name: reference.specifier ?? "[computed]",
      dynamic:
        reference.kind === "dynamic-import" || reference.specifier === null,
      mechanism: reference.kind,
      metadata: moduleMetadata(reference.module_key),
    });
  for (const endpoint of analysis.endpoints)
    emit(endpoint.location, {
      kind: "signal",
      category: "endpoint",
      name: endpoint.kind,
      mechanism: endpoint.mechanism,
      value: pathLabel(endpoint.value),
      metadata: moduleMetadata(endpoint.module_key),
    });
  for (const storage of analysis.storage)
    emit(storage.location, {
      kind: "signal",
      category: "storage",
      name: storage.kind,
      mechanism: storage.mechanism,
      ...(storage.name === null ? {} : { value: storage.name }),
      metadata: moduleMetadata(storage.module_key),
    });
  for (const ipc of analysis.electron.ipc)
    emit(ipc.location, {
      kind: "signal",
      category: "ipc",
      name: `${ipc.side === "main" ? "ipcMain" : "ipcRenderer"}.${ipc.operation}`,
      mechanism: ipc.mode,
      ...(ipc.channel === null ? { dynamic: true } : { value: ipc.channel }),
      metadata: {
        ...moduleMetadata(ipc.module_key),
        side: ipc.side,
        channelKind: ipc.channel === null ? "dynamic" : "literal",
        receiverIdentity: "electron-module",
        handlerKind: ipc.handler_kind,
        handlerLine: ipc.handler_location?.start.line ?? null,
        resolutionBasis: ipc.resolution_basis ?? "lexical-identity",
      },
    });
  for (const window of analysis.electron.browser_windows)
    emit(window.location, {
      kind: "signal",
      category: "browser-window",
      name: "BrowserWindow",
      ...(window.preload_path === null ? {} : { value: window.preload_path }),
      metadata: {
        ...moduleMetadata(window.module_key),
        optionsStatus: window.options_status,
        webPreferencesStatus: window.web_preferences_status,
      },
    });
  for (const bridge of analysis.electron.context_bridge_apis) {
    emit(bridge.location, {
      kind: "signal",
      category: "bridge",
      name: "contextBridge",
      ...(bridge.api_key === null
        ? { dynamic: true }
        : { value: bridge.api_key }),
      metadata: {
        ...moduleMetadata(bridge.module_key),
        world: bridge.world,
        apiStatus: bridge.api_status,
        unknownMembers: bridge.unknown_members,
      },
    });
    for (const member of bridge.members)
      emit(bridge.location, {
        kind: "signal",
        category: "bridge-member",
        name: member,
        ...(bridge.api_key === null ? {} : { value: bridge.api_key }),
        metadata: moduleMetadata(bridge.module_key),
      });
  }
  for (const role of analysis.role_paths)
    emit(role.location, {
      kind: "signal",
      category: "role-path",
      name: role.role,
      value: role.path,
      mechanism: role.mechanism,
      metadata: {
        ...moduleMetadata(role.module_key),
        resolutionContext: role.resolution_context,
      },
    });
  for (const utility of analysis.electron.utility_processes)
    emit(utility.location, {
      kind: "signal",
      category: "utility-process",
      name: "utilityProcess.fork",
      ...(utility.module_path === null
        ? { dynamic: true }
        : { value: utility.module_path }),
      metadata: moduleMetadata(utility.module_key),
    });
  for (const addon of analysis.electron.native_addon_bindings)
    emit(addon.location, {
      kind: "import",
      category: "native-addon",
      name: addon.specifier,
      mechanism: addon.binding_kind,
      metadata: {
        ...moduleMetadata(addon.module_key),
        namespaceAccess: addon.namespace_access ?? null,
        dynamicMemberAccess: addon.dynamic_member_access ?? null,
      },
    });
  for (const validation of analysis.electron.sender_validations)
    emit(validation.location, {
      kind: "signal",
      category: "sender-validation",
      name: validation.subject,
      mechanism: validation.mechanism,
      metadata: {
        ...moduleMetadata(validation.module_key),
        enforcement: "unknown",
        expectedKind: validation.expected.status,
      },
    });
  for (const registration of analysis.bundler_registrations) {
    for (const module of registration.modules)
      emit(module.location, {
        kind: "declaration",
        category: "bundle-module",
        name: module.module_key,
        mechanism: registration.bundler,
        metadata: {
          runtime: label(registration.runtime).value,
          sourceSha256: module.source_sha256,
          structuralFingerprintSha256: module.structural_fingerprint_sha256,
        },
      });
  }
  for (const map of analysis.source_map_urls)
    emit(map.location, {
      kind: "signal",
      category: "source-map",
      name: "sourceMappingURL",
      value: pathLabel(map.declared_url),
      metadata: {
        inline: /^data:/i.test(map.declared_url),
        contentsReturned: false,
      },
    });
  if (applicationAnalysis.omittedFindings) {
    applicationAnalysis.status = expired(request) ? "limited" : "partial";
    applicationAnalysis.limitations.push(
      "The fact allowance or host deadline omitted projected findings.",
    );
  }
  return result;
}
