/**
 * The ESLint (React stack) adapter that realises {@link BOUNDARY_SPEC}. This is the frontend analog
 * of the backend `terp.arch` harness: it keeps all app source on the centralized contract and app
 * modules independent, so a non-technical user or a coding agent cannot introduce drift or a
 * security gap.
 *
 * There are no modes and no severity dial — every rule is an error, always (exactly like the
 * backend gate). The only pressure valve is the governed escape hatch: a justified
 * `// terp-allow-<rule>: <reason>` marker naming the Terp Standard catalog rule (see
 * {@link suppressWithMarkers}), whose counts must match the app's checked-in
 * `escape-hatch-budget.json` (see ./budget.js).
 *
 * Loaded by Node (an ESLint flat config), so it is plain ESM JavaScript — not TypeScript.
 */

import fs from "node:fs";
import path from "node:path";

import { localModuleSource, moduleClassNames, moduleImports } from "./cssModules.js";
import { frameworkStringsVisitor } from "./frameworkStrings.js";
import { tokenContrast } from "./tokenContrast.js";
import { isLocaleCatalogText, looksLikeLocaleCatalog } from "./localeCatalogs.js";
import tseslint from "typescript-eslint";

import {
  LAYOUT_CONTRACTS,
  LAYOUT_CONTRACT_FILE,
  headlineViolationMessage,
  slotViolationMessage,
  summaryViolationMessage,
} from "./layouts.js";
import { BOUNDARY_SPEC } from "./spec.js";

/** The usual ways an app imports its own source by a root-anchored path (`@/`, `~/`, `/`, `src/`). */
const APP_ROOT_ALIAS = /^(?:@\/|~\/|\/|src\/)/;

/** The app-module name a file/import path belongs to (the segment after `modules/`), or null. */
function moduleOf(filePath) {
  const parts = String(filePath).split(/[/\\]/);
  const index = parts.lastIndexOf("modules");
  return index !== -1 && index + 1 < parts.length ? parts[index + 1] : null;
}

/**
 * A module never imports a sibling module (leaf domains stay independent) — the frontend analog of
 * `terp.arch`'s `no_cross_module_imports`. Relative imports are resolved before the check, so
 * `../other/thing` from `modules/a/` is caught as a `modules/other` import, not hidden by its spelling.
 *
 * Code outside every module never imports into one either (ADR 0175). Shared code is what modules
 * depend on, never the other way round, and the reverse edge is a laundering route: a helper that
 * re-exports `modules/billing/internal` hands billing's internals to every module that imports the
 * helper, and the module-to-module check never sees a sibling path. The bootstrap discovers modules
 * with `import.meta.glob`, which is not an import edge, so composing the app is untouched.
 */
const noCrossModuleImports = {
  meta: {
    type: "problem",
    docs: {
      description:
        "Disallow imports between sibling app modules, and from code outside every module into one.",
    },
    schema: [],
  },
  create(context) {
    // physicalFilename: the on-disk file (the escape-hatch processor lints a virtual block).
    const filename = context.physicalFilename || context.filename;
    const own = moduleOf(filename);
    const check = (node) => {
      const source = node.source && node.source.value;
      if (typeof source !== "string") {
        return;
      }
      // A relative path is resolved; a non-relative one names the app only through an app-root
      // alias. Any other bare specifier is a dependency, and a `modules` segment in a package's
      // own path (`core-js/modules/es.promise`) is not an app module.
      const target = source.startsWith(".")
        ? path.resolve(path.dirname(filename), source)
        : APP_ROOT_ALIAS.test(source)
          ? source
          : null;
      const other = target === null ? null : moduleOf(target);
      if (other === null || other === own) {
        return;
      }
      context.report({
        node,
        message:
          own === null
            ? `Code outside every module must not import from module "${other}"; modules ` +
              "depend on shared code, never the other way round. Move what both need out of " +
              "the module (or into the framework packages), or keep it inside the module."
            : `App module "${own}" must not import sibling module "${other}"; modules stay ` +
              "independent (share through the framework packages, not each other).",
      });
    };
    return {
      ImportDeclaration: check,
      ImportExpression: check,
      ExportNamedDeclaration: (node) => node.source && check(node),
      ExportAllDeclaration: check,
    };
  },
};

const generatedClientMessage =
  "Use the generated typed client (useTerpClient), not a raw request that skips auth and the contract.";

function jsxName(node) {
  if (!node) {
    return null;
  }
  if (node.type === "JSXIdentifier") {
    return node.name;
  }
  if (node.type === "JSXMemberExpression") {
    const object = jsxName(node.object);
    return object ? `${object}.${node.property.name}` : node.property.name;
  }
  return null;
}

function getJsxAttribute(openingElement, name) {
  return openingElement.attributes.find(
    (attribute) => attribute.type === "JSXAttribute" && jsxName(attribute.name) === name,
  );
}

function unwrapExpression(node) {
  let current = node;
  while (
    current &&
    ["ChainExpression", "TSAsExpression", "TSNonNullExpression", "TSSatisfiesExpression",
      "TypeCastExpression"].includes(current.type)
  ) {
    current = current.expression;
  }
  return current;
}

function staticStringFromJsxValue(value) {
  if (!value) {
    return null;
  }
  if (value.type === "Literal" && typeof value.value === "string") {
    return value.value;
  }
  if (value.type === "JSXExpressionContainer") {
    return staticString(value.expression);
  }
  return null;
}

function templateStartsWithJavascript(value) {
  if (value?.type !== "JSXExpressionContainer") {
    return false;
  }
  const expression = value.expression;
  if (expression.type !== "TemplateLiteral") {
    return false;
  }
  const first = expression.quasis[0]?.value.cooked ?? expression.quasis[0]?.value.raw ?? "";
  return /^\s*javascript\s*:/i.test(first);
}

function memberName(node) {
  if (!node || node.type !== "MemberExpression" || node.computed) {
    return null;
  }
  if (node.property.type === "Identifier") {
    return node.property.name;
  }
  return null;
}

function isObjectNamed(node, names) {
  return node?.type === "Identifier" && names.includes(node.name);
}

function isDocumentObject(node) {
  if (isObjectNamed(node, ["document"])) {
    return true;
  }
  return (
    node?.type === "MemberExpression" &&
    !node.computed &&
    memberName(node) === "document" &&
    isObjectNamed(node.object, ["window", "globalThis"])
  );
}

/** How many strings an expression is followed to: concatenation multiplies its branches, and an
 *  attribute that spells more is no `type` written by hand. */
const POSSIBLE_STRINGS_CAP = 64;

function joinEach(lefts, rights) {
  const joined = [];
  for (const left of lefts) {
    for (const right of rights) {
      if (joined.length >= POSSIBLE_STRINGS_CAP) return joined;
      joined.push(left + right);
    }
  }
  return joined;
}

/**
 * Every string *node* can evaluate to where the source spells it: a string, a template, each
 * branch of a conditional and of `??`, `||` and `&&`, a concatenation of those, the last of a
 * comma sequence, and the expression under `as`, `satisfies` and `!`. A name, a call or a
 * member read is followed by no rule here, and contributes nothing.
 */
function possibleStrings(node) {
  const value = unwrapExpression(node);
  switch (value?.type) {
    case "Literal":
      return typeof value.value === "string" ? [value.value] : [];
    case "TemplateLiteral":
      return value.expressions.reduce(
        (sofar, expression, index) => {
          const tail = value.quasis[index + 1].value.cooked ?? value.quasis[index + 1].value.raw;
          return joinEach(sofar, possibleStrings(expression).map((part) => part + tail));
        },
        [value.quasis[0].value.cooked ?? value.quasis[0].value.raw],
      );
    case "ConditionalExpression":
      return [...possibleStrings(value.consequent), ...possibleStrings(value.alternate)];
    case "LogicalExpression":
      return [...possibleStrings(value.left), ...possibleStrings(value.right)];
    case "SequenceExpression":
      return possibleStrings(value.expressions.at(-1));
    case "BinaryExpression":
      return value.operator === "+" ? joinEach(possibleStrings(value.left), possibleStrings(value.right)) : [];
    default:
      return [];
  }
}

/**
 * A `type` attribute that can be `datetime-local` (ADR 0206), however the value is spelled
 * inline: a string, a template, a branch of a conditional or of `??`, a concatenation, or under
 * `as const` or `satisfies`. The browser reads the type case-insensitively, so this does too.
 */
const timestampInputsCarryTheirOffset = {
  meta: {
    type: "problem",
    docs: { description: "Disallow a datetime-local input, whose value names no instant." },
    schema: [],
  },
  create(context) {
    return {
      JSXAttribute(node) {
        if (jsxName(node.name) !== "type" || !node.value) return;
        const value = node.value.type === "JSXExpressionContainer" ? node.value.expression : node.value;
        if (possibleStrings(value).some((text) => /^datetime-local$/i.test(text))) {
          context.report({ node, message: localDateTimeMessage });
        }
      },
    };
  },
};

const noUnsafeTargetBlank = {
  meta: {
    type: "problem",
    docs: { description: "Require rel=noopener on static target=_blank links." },
    schema: [],
  },
  create(context) {
    return {
      JSXOpeningElement(node) {
        const target = getJsxAttribute(node, "target");
        if (staticStringFromJsxValue(target?.value) !== "_blank") {
          return;
        }
        const rel = staticStringFromJsxValue(getJsxAttribute(node, "rel")?.value);
        const tokens = new Set(String(rel ?? "").toLowerCase().split(/\s+/).filter(Boolean));
        if (!tokens.has("noopener")) {
          context.report({
            node: target,
            message:
              'target="_blank" must include rel="noopener" to prevent opener access; ' +
              'rel="noopener noreferrer" is recommended.',
          });
        }
      },
    };
  },
};

const noUnsafeHref = {
  meta: {
    type: "problem",
    docs: { description: "Disallow javascript: URLs in static href/src JSX attributes." },
    schema: [],
  },
  create(context) {
    const check = (node) => {
      const name = jsxName(node.name);
      if (name !== "href" && name !== "src") {
        return;
      }
      const literal = staticStringFromJsxValue(node.value);
      if (
        (literal !== null && /^\s*javascript\s*:/i.test(literal)) ||
        templateStartsWithJavascript(node.value)
      ) {
        context.report({
          node,
          message:
            "javascript: URLs are forbidden in href/src attributes; " +
            "route through safe components or typed data.",
        });
      }
    };
    return { JSXAttribute: check };
  },
};

const noDomHtmlInjection = {
  meta: {
    type: "problem",
    docs: { description: "Disallow direct DOM HTML injection sinks." },
    schema: [],
  },
  create(context) {
    const htmlProperties = new Set(["innerHTML", "outerHTML", "insertAdjacentHTML"]);
    return {
      JSXOpeningElement(node) {
        if (jsxName(node.name) === "iframe") {
          const srcDoc = getJsxAttribute(node, "srcDoc");
          if (srcDoc) {
            context.report({
              node: srcDoc,
              message: "iframe srcDoc injects HTML and is forbidden; render trusted components instead.",
            });
          }
        }
      },
      AssignmentExpression(node) {
        const property = memberName(node.left);
        if (htmlProperties.has(property)) {
          context.report({
            node: node.left,
            message: `${property} injects HTML and is forbidden; render text/components or use an allowlisted sanitizer.`,
          });
        }
      },
      CallExpression(node) {
        const callee = node.callee;
        const property = memberName(callee);
        if (
          htmlProperties.has(property) ||
          (isDocumentObject(callee?.object) && ["write", "writeln"].includes(property))
        ) {
          context.report({
            node: callee,
            message: `${property} injects HTML and is forbidden; render text/components or use an allowlisted sanitizer.`,
          });
        }
      },
    };
  },
};

const noEval = {
  meta: {
    type: "problem",
    docs: { description: "Disallow eval and Function constructors." },
    schema: [],
  },
  create(context) {
    return {
      CallExpression(node) {
        if (
          (node.callee.type === "Identifier" && node.callee.name === "eval") ||
          (memberName(node.callee) === "eval" && isObjectNamed(node.callee.object, ["window", "globalThis"]))
        ) {
          context.report({
            node: node.callee,
            message: "eval() is forbidden; execute explicit typed code paths instead.",
          });
        }
      },
      NewExpression(node) {
        if (
          (node.callee.type === "Identifier" && node.callee.name === "Function") ||
          (memberName(node.callee) === "Function" && isObjectNamed(node.callee.object, ["window", "globalThis"]))
        ) {
          context.report({
            node: node.callee,
            message: "new Function() is forbidden; execute explicit typed code paths instead.",
          });
        }
      },
    };
  },
};

/**
 * JSX attributes that carry user-facing text on some component.
 *
 * DataView's own string keys (`columns`, `loading`, `pageOf`, …) are not here. They are text
 * only as keys of a DataView `strings` object, which {@link UI_TEXT_PROPERTIES} covers; as a
 * JSX attribute the same name belongs to a prop that is not text at all — `<Grid
 * columns="auto">`, `<DetailList columns="auto">`, `<img loading="lazy">` — and reporting
 * those left an app only an escape marker to get past a layout keyword. No react-core component declares any of
 * them as a text prop; `searchPlaceholder` (DataView's own) and `actions` (a rendered
 * `ReactNode` slot) do, and stay.
 */
const UI_TEXT_ATTRIBUTES = new Set([
  "actions",
  "aria-description",
  "aria-label",
  "aria-placeholder",
  "alt",
  "ariaLabel",
  "broadenedLabel",
  "cancelLabel",
  "caption",
  "confirmLabel",
  "content",
  "createPlaceholder",
  "description",
  "emptyMessage",
  "header",
  "hint",
  "label",
  "errorMessage",
  "messageLabel",
  "sendLabel",
  "transcriptLabel",
  "workingLabel",
  "loadingText",
  "noOptionsText",
  "placeholder",
  "removeLabel",
  "searchPlaceholder",
  "source",
  "stat",
  "subtitle",
  "summary",
  "title",
  "tooltip",
  "triggerLabel",
]);
const UI_TEXT_PROPERTIES = new Set([
  "actions",
  "authorLabel",
  "alt",
  "aria-description",
  "aria-label",
  "aria-placeholder",
  "ariaLabel",
  "broadenedLabel",
  "cancelLabel",
  "cardView",
  "caption",
  "clearFilters",
  "clearSearch",
  "clearSelection",
  "collapseRow",
  "columns",
  "confirmLabel",
  "content",
  "createPlaceholder",
  "description",
  "empty",
  "emptyMessage",
  "errorTitle",
  "expandRow",
  "firstPage",
  "header",
  "hint",
  "label",
  "errorMessage",
  "messageLabel",
  "sendLabel",
  "transcriptLabel",
  "workingLabel",
  "lastPage",
  "loading",
  "loadingText",
  "moreActions",
  "moveDown",
  "moveUp",
  "nextPage",
  "noOptionsText",
  "noSearchResults",
  "mobileTitle",
  "openRow",
  "pageOf",
  "pageSize",
  "placeholder",
  "previousPage",
  "refreshing",
  "removeLabel",
  "resizeColumn",
  "resultsRange",
  "searchPlaceholder",
  "selectAllPage",
  "selectAllResults",
  "selected",
  "selectRow",
  "source",
  "stat",
  "subtitle",
  "tableView",
  "title",
  "tooltip",
  "triggerLabel",
  "viewOptions",
]);

function staticString(node) {
  const value = unwrapExpression(node);
  if (value?.type === "Literal" && typeof value.value === "string") return value.value;
  if (value?.type === "TemplateLiteral" && value.expressions.length === 0) {
    return value.quasis.map((part) => part.value.cooked ?? part.value.raw).join("");
  }
  return null;
}

function containsAuthoredCopy(value) {
  return typeof value === "string" && /\p{L}/u.test(value);
}

function isInsideCode(node) {
  let parent = node.parent;
  while (parent) {
    if (parent.type === "JSXElement" && jsxName(parent.openingElement.name) === "Code") return true;
    parent = parent.parent;
  }
  return false;
}

function propertyName(node) {
  if (!node || node.computed) return null;
  if (node.key.type === "Identifier") return node.key.name;
  return typeof node.key.value === "string" ? node.key.value : null;
}

function isStaticDescriptor(node) {
  const value = unwrapExpression(node);
  if (value?.type !== "ObjectExpression") return false;
  const named = (name) => value.properties.find(
    (entry) => entry.type === "Property" && propertyName(entry) === name,
  );
  return staticString(named("id")?.value) !== null && staticString(named("message")?.value) !== null;
}

/**
 * Binary operators whose operands are never rendered. The result is a boolean, so an
 * authored-looking literal on either side is a value being *tested* -- the rule's subject
 * is "static app-authored UI copy", and a state token compared against is neither authored
 * copy nor rendered.
 */
const NON_RENDERING_COMPARISONS = new Set([
  "===",
  "!==",
  "==",
  "!=",
  "<",
  "<=",
  ">",
  ">=",
  "in",
  "instanceof",
]);

/** Authored string fragments in expressions that render or feed a known UiText property. */
function containsStaticAuthoredCopy(node) {
  const value = unwrapExpression(node);
  if (!value) return false;
  const direct = staticString(value);
  if (containsAuthoredCopy(direct)) return true;
  if (value.type === "TemplateLiteral") {
    return value.quasis.some((part) =>
      containsAuthoredCopy(part.value.cooked ?? part.value.raw),
    );
  }
  if (value.type === "ConditionalExpression") {
    return containsStaticAuthoredCopy(value.consequent) || containsStaticAuthoredCopy(value.alternate);
  }
  if (value.type === "BinaryExpression") {
    // A comparison renders neither operand: the expression evaluates to a boolean, so the
    // literal in `status === "paused"` is a state token being tested and never reaches a
    // screen in any locale. Every other binary operator keeps the broad reading -- `+` is
    // string concatenation and can render either side.
    if (NON_RENDERING_COMPARISONS.has(value.operator)) return false;
    return containsStaticAuthoredCopy(value.left) || containsStaticAuthoredCopy(value.right);
  }
  if (value.type === "LogicalExpression") {
    // `&&` is the same story on one side only: the left operand is the test and the right
    // is what renders, so `{loading && "Loading"}` is copy and `{"Loading" && loading}`
    // evaluates to `loading` and is not. `||` and `??` can render either side and keep the
    // broad reading. This is the distinction the ConditionalExpression branch above already
    // draws by walking `consequent` / `alternate` and not `test`.
    if (value.operator === "&&") return containsStaticAuthoredCopy(value.right);
    return containsStaticAuthoredCopy(value.left) || containsStaticAuthoredCopy(value.right);
  }
  if (value.type === "ArrayExpression") {
    return value.elements.some((entry) => entry !== null && containsStaticAuthoredCopy(entry));
  }
  if (value.type === "SequenceExpression") {
    return value.expressions.some((entry) => containsStaticAuthoredCopy(entry));
  }
  if (value.type === "ObjectExpression") {
    if (isStaticDescriptor(value)) return false;
    return value.properties.some(
      (entry) => entry.type === "Property" && containsStaticAuthoredCopy(entry.value),
    );
  }
  return false;
}

/** What a route's `params` says of each parameter in its path (ADR 0277). */
const ROUTE_PARAM_KINDS = new Set(["uuid", "integer", "slug", "string"]);

/**
 * Whether *property* names the kind of a route's parameter: `params: { title: "string" }`. It is
 * no text, though a parameter can have the name of a component's text property.
 */
function isRouteParamKind(property) {
  const declaration = property.parent?.parent;
  return declaration?.type === "Property" && propertyName(declaration) === "params" &&
    ROUTE_PARAM_KINDS.has(staticString(property.value));
}

const untranslatedMessage =
  "Static user-facing text must use a UiText descriptor or <Trans id=... message=... /> " +
  "and must be present in frontend/i18n.json.";
// The report on a literal where a locale catalog's label or strings would be, in a literal the
// rule cannot tell is a catalog: a catalog's text is its translations, not copy.
const unmarkedCatalogMessage =
  `${untranslatedMessage} If this is a locale catalog, type it LocaleCatalog from ` +
  "@terpjs/react-core, or pass it to defineAppLocales in this file: a catalog's label and " +
  "strings are its translations, and are not reported then.";

/** Build-time extraction half of the app translation contract. */
const noUntranslatedUi = {
  meta: {
    type: "problem",
    docs: { description: "Require static app-authored UI copy to use the translation seam." },
    schema: [],
  },
  create(context) {
    const report = (node) => context.report({ node, message: untranslatedMessage });
    const toastHookNames = new Set();
    const reactCoreNamespaces = new Set();
    const toastBindings = new Set();
    const toastMethodBindings = new Set();
    const toastMethods = new Set(["success", "error", "warning"]);
    const isToastHookCall = (node) => {
      if (node?.type !== "CallExpression") return false;
      if (node.callee.type === "Identifier") {
        return toastHookNames.has(node.callee.name);
      }
      return (
        node.callee.type === "MemberExpression" &&
        memberName(node.callee) === "useToast" &&
        node.callee.object.type === "Identifier" &&
        reactCoreNamespaces.has(node.callee.object.name)
      );
    };
    return {
      ImportDeclaration(node) {
        if (node.source.value !== "@terpjs/react-core") return;
        for (const specifier of node.specifiers) {
          if (
            specifier.type === "ImportSpecifier" &&
            (specifier.imported.name ?? specifier.imported.value) === "useToast"
          ) {
            toastHookNames.add(specifier.local.name);
          }
          if (specifier.type === "ImportNamespaceSpecifier") {
            reactCoreNamespaces.add(specifier.local.name);
          }
        }
      },
      VariableDeclarator(node) {
        if (!isToastHookCall(node.init)) return;
        if (node.id.type === "Identifier") {
          toastBindings.add(node.id.name);
          return;
        }
        if (node.id.type === "ObjectPattern") {
          for (const entry of node.id.properties) {
            if (
              entry.type === "Property" &&
              toastMethods.has(propertyName(entry)) &&
              entry.value.type === "Identifier"
            ) {
              toastMethodBindings.add(entry.value.name);
            }
          }
        }
      },
      CallExpression(node) {
        let feedback = false;
        if (
          node.callee.type === "MemberExpression" &&
          node.callee.object.type === "Identifier" &&
          toastBindings.has(node.callee.object.name) &&
          toastMethods.has(memberName(node.callee))
        ) {
          feedback = true;
        } else if (
          node.callee.type === "Identifier" &&
          toastMethodBindings.has(node.callee.name)
        ) {
          feedback = true;
        }
        if (feedback && containsStaticAuthoredCopy(node.arguments[0])) {
          report(node.arguments[0]);
        }
      },
      JSXText(node) {
        if (!isInsideCode(node) && containsAuthoredCopy(node.value)) report(node);
      },
      JSXExpressionContainer(node) {
        if (!["JSXElement", "JSXFragment"].includes(node.parent?.type) || isInsideCode(node)) return;
        if (containsStaticAuthoredCopy(node.expression)) report(node);
      },
      JSXAttribute(node) {
        const name = jsxName(node.name);
        if (!UI_TEXT_ATTRIBUTES.has(name)) return;
        const expression = node.value?.type === "JSXExpressionContainer"
          ? node.value.expression
          : node.value;
        if (containsStaticAuthoredCopy(expression)) report(node);
      },
      Property(node) {
        if (!UI_TEXT_PROPERTIES.has(propertyName(node))) return;
        if (!containsStaticAuthoredCopy(node.value) || isRouteParamKind(node)) return;
        // A locale catalog's label and strings are what it translates to, not copy.
        if (isLocaleCatalogText(context, node)) return;
        context.report({
          node,
          message: looksLikeLocaleCatalog(node) ? unmarkedCatalogMessage : untranslatedMessage,
        });
      },
    };
  },
};

/** Read the one authoritative locale declaration at the ESLint app root. */
export function activeI18nDeclaration(appRoot) {
  const file = path.join(appRoot, "i18n.json");
  if (!fs.existsSync(file)) return null;
  try {
    const source = fs.readFileSync(file, "utf8");
    return { file, source, declaration: JSON.parse(source), error: null };
  } catch (error) {
    return { file, declaration: null, error: String(error) };
  }
}

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Return the first fail-closed declaration problem, or null when its shape is sound. */
export function i18nDeclarationProblem(active) {
  if (active.error !== null) return `${active.file} is not valid JSON; ${active.error}`;
  const declaration = active.declaration;
  if (!isRecord(declaration)) return `${active.file} must contain a JSON object.`;
  const source = declaration.sourceLocale;
  if (typeof source !== "string" || source.trim() === "") {
    return `${active.file} must declare a non-empty sourceLocale.`;
  }
  if (!isRecord(declaration.locales) || !isRecord(declaration.locales[source])) {
    return `${active.file} must contain a locales map that includes sourceLocale "${source}".`;
  }
  for (const [code, catalog] of Object.entries(declaration.locales)) {
    if (code.trim() === "" || !isRecord(catalog)) {
      return `${active.file} locale entries must be non-empty codes mapped to objects.`;
    }
    if (catalog.messages !== undefined && !isRecord(catalog.messages)) {
      return `${active.file} locale "${code}" messages must be an object.`;
    }
    for (const [id, translated] of Object.entries(catalog.messages ?? {})) {
      if (id.trim() === "" || typeof translated !== "string" || translated.trim() === "") {
        return `${active.file} locale "${code}" has an empty or invalid message entry.`;
      }
    }
    if (
      catalog.allowIdentical !== undefined &&
      (!Array.isArray(catalog.allowIdentical) ||
        catalog.allowIdentical.some((id) => typeof id !== "string" || id.trim() === ""))
    ) {
      return `${active.file} locale "${code}" allowIdentical must be an array of non-empty ids.`;
    }
    const allowed = catalog.allowIdentical ?? [];
    if (new Set(allowed).size !== allowed.length) {
      return `${active.file} locale "${code}" allowIdentical contains duplicate ids.`;
    }
    const stale = allowed.find((id) => typeof catalog.messages?.[id] !== "string");
    if (stale !== undefined) {
      return `${active.file} locale "${code}" allowIdentical names missing message "${stale}".`;
    }
  }
  return null;
}

function objectStringProperty(node, name) {
  const property = node.properties.find(
    (entry) => entry.type === "Property" && propertyName(entry) === name,
  );
  return property ? staticString(property.value) : null;
}

/** The parameter names of the function nearest *node*, when they are plain identifiers. */
function enclosingParameterNames(node) {
  let current = node.parent;
  while (current) {
    if (
      current.type === "ArrowFunctionExpression" ||
      current.type === "FunctionExpression" ||
      current.type === "FunctionDeclaration"
    ) {
      return new Set(
        current.params
          .map((param) => (param.type === "AssignmentPattern" ? param.left : param))
          .filter((param) => param.type === "Identifier")
          .map((param) => param.name),
      );
    }
    current = current.parent;
  }
  return new Set();
}

/**
 * Whether *node* is `{ id, message }` built from the enclosing function's own parameters.
 *
 * `(id, message) => ({ id, message })` is a descriptor factory: every call through it —
 * `title={msg("widgets.title", "Widgets")}` — carries its copy in a call's arguments, where
 * the catalog inventory never looks, so a target locale can be missing the entry and the
 * gate stays green. A business record keeps its shape without this form (`(record) => ({
 * id: record.id, message: record.text })`), and a helper that takes one object keeps a
 * literal descriptor at every call site, so only the positional factory is refused.
 */
function isDescriptorFactory(node) {
  const valueOf = (name) =>
    unwrapExpression(
      node.properties.find(
        (entry) => entry.type === "Property" && propertyName(entry) === name,
      )?.value,
    );
  const id = valueOf("id");
  const message = valueOf("message");
  if (id?.type !== "Identifier" || message?.type !== "Identifier") return false;
  const parameters = enclosingParameterNames(node);
  return parameters.has(id.name) && parameters.has(message.name);
}

const descriptorFactoryMessage =
  "A UiText descriptor built from a function's parameters hides every call through it from " +
  "frontend/i18n.json, so a missing translation passes the gate. Write the descriptor where " +
  'the text is used — { id: "…", message: "…" } or <Trans id=… message=… /> — and drop the ' +
  "helper. If this object is business data rather than UI copy, build it from the record " +
  "(record.id, record.text) instead of from bare parameters.";

function transDescriptor(node) {
  if (jsxName(node.name) !== "Trans") return null;
  const id = staticStringFromJsxValue(getJsxAttribute(node, "id")?.value);
  const message = staticStringFromJsxValue(getJsxAttribute(node, "message")?.value);
  return typeof id === "string" && typeof message === "string" ? { id, message } : null;
}

export function translationOwner(filename) {
  return /(?:^|\/)src\/modules\/([^/]+)\//.exec(filename.replaceAll("\\", "/"))?.[1];
}

/** Locate the opening quote so the migration preserves escapes, JSX entities and TS casts. */
export function literalUiText(node) {
  if (node.type === "ObjectExpression") {
    const id = objectStringProperty(node, "id");
    const message = objectStringProperty(node, "message");
    if (id === null || message === null) return null;
    const property = node.properties.find(
      (entry) => entry.type === "Property" && propertyName(entry) === "id",
    );
    return { id, message, literal: unwrapExpression(property.value) };
  }
  if (node.type !== "JSXOpeningElement") return null;
  const descriptor = transDescriptor(node);
  if (!descriptor) return null;
  const value = getJsxAttribute(node, "id").value;
  const literal = value.type === "JSXExpressionContainer" ? unwrapExpression(value.expression) : value;
  return { ...descriptor, literal };
}

const localeCatalogsComplete = {
  meta: {
    type: "problem",
    docs: { description: "Require every UiText id in every declared target locale." },
    schema: [],
  },
  create(context) {
    // frontend/i18n.json is singular and rooted beside eslint.config.js. Walking
    // upward from each source file would let a nested i18n.json shadow the app's
    // declared target set and silently waive translations for one subtree.
    const active = activeI18nDeclaration(context.cwd);
    const declarationProblem = active === null ? null : i18nDeclarationProblem(active);
    if (declarationProblem !== null) {
      return {
        Program(node) {
          context.report({ node, message: declarationProblem });
        },
      };
    }
    const declaration = active?.declaration;
    // Framework strings are checked where the app merges them, at its defineAppLocales call.
    const frameworkStrings = frameworkStringsVisitor(context, active);

    const check = (node, descriptor) => {
      if (descriptor === null) return;
      if (descriptor.id.trim() === "" || descriptor.message.trim() === "") {
        context.report({
          node,
          message: "UiText descriptors require non-empty static id and message values.",
        });
        return;
      }
      const owner = translationOwner(context.filename);
      if (owner && !descriptor.id.startsWith(owner + ".")) {
        context.report({
          node,
          message: `Module '${owner}' declares translation '${descriptor.id}'. Start the key with '${owner}.'`,
        });
      }
      if (declaration === undefined) {
        context.report({
          node,
          message:
            `Translation "${descriptor.id}" has no frontend/i18n.json declaration. ` +
            "Restore the catalog and translate every target locale.",
        });
        return;
      }
      const problems = [];
      for (const [code, catalog] of Object.entries(declaration.locales)) {
        if (code === declaration.sourceLocale) continue;
        const translated = catalog?.messages?.[descriptor.id];
        if (typeof translated !== "string" || translated.trim() === "") {
          problems.push(`${code}: missing`);
        } else if (
          translated === descriptor.message &&
          !(Array.isArray(catalog.allowIdentical) && catalog.allowIdentical.includes(descriptor.id))
        ) {
          problems.push(`${code}: copied source (add allowIdentical only when intentional)`);
        } else if (
          translated !== descriptor.message &&
          Array.isArray(catalog.allowIdentical) &&
          catalog.allowIdentical.includes(descriptor.id)
        ) {
          problems.push(`${code}: stale allowIdentical entry (translation no longer matches source)`);
        }
      }
      if (problems.length > 0) {
        context.report({
          node,
          message: `Translation "${descriptor.id}" is incomplete in frontend/i18n.json (${problems.join(", ")}).`,
        });
      }
    };
    return {
      CallExpression: frameworkStrings.CallExpression,
      ObjectExpression(node) {
        const hasId = node.properties.some(
          (entry) => entry.type === "Property" && propertyName(entry) === "id",
        );
        const hasMessage = node.properties.some(
          (entry) => entry.type === "Property" && propertyName(entry) === "message",
        );
        if (!hasId || !hasMessage) return;
        if (isDescriptorFactory(node)) {
          context.report({ node, message: descriptorFactoryMessage });
          return;
        }
        const id = objectStringProperty(node, "id");
        const message = objectStringProperty(node, "message");
        // The id/message pair is also a common dynamic business-data shape. With
        // no authored literal there is nothing for the static catalog to inventory;
        // if such a value is later used as UiText, LocaleProvider is the runtime
        // backstop. The one dynamic shape refused above is the positional factory,
        // whose values are the caller's literals under another name. One static half does identify a malformed descriptor and must
        // not let its authored copy escape the catalog.
        if (id === null && message === null) return;
        if (id === null || message === null) {
          context.report({
            node,
            message: "UiText descriptors require static non-empty id and message values.",
          });
          return;
        }
        check(node, { id, message });
      },
      JSXOpeningElement(node) {
        if (jsxName(node.name) !== "Trans") return;
        const descriptor = transDescriptor(node);
        if (descriptor === null) {
          // A spread is the one shape with a sanctioned alternative, and the generic
          // message sent authors looking for a way to make the spread work instead.
          // One descriptor shared by two screens is ordinary; what cannot be shared is
          // the JSX-body spelling of it, because the catalog is inventoried statically
          // and `{...DESCRIPTOR}` carries no attributes to read. The resolver renders
          // the same copy from the same constant, so name it rather than the refusal.
          const spread = node.attributes.some(
            (attribute) => attribute.type === "JSXSpreadAttribute",
          );
          context.report({
            node,
            message: spread
              ? "<Trans> reads its id and message as static attributes, so a shared UiText " +
                "constant cannot be spread into it. Render the same constant through the " +
                "resolver instead: const text = useUiText() in the component, then " +
                "{text(DESCRIPTOR)} where the copy goes."
              : "<Trans> requires static non-empty id and message attributes.",
          });
          return;
        }
        check(node, descriptor);
      },
    };
  },
};

/** Find the app's checked-in layout-contract config upward from *dir*; null = no contract. */
export function activeLayoutContract(dir) {
  let current = dir;
  for (;;) {
    const file = path.join(current, LAYOUT_CONTRACT_FILE);
    if (fs.existsSync(file)) {
      try {
        const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
        return typeof parsed.contract === "string" ? parsed.contract : null;
      } catch {
        return null;
      }
    }
    const parent = path.dirname(current);
    if (parent === current) {
      return null;
    }
    current = parent;
  }
}

/**
 * The build-time half of the slot-typed layout contract control (ADR 0079): when the app
 * has opted into a contract (a checked-in `layout-contract.json`, or the rule option in
 * tests), the static JSX children of each governed page archetype must be components the
 * contract allows in that slot. Dynamic children (`{...}` expressions) are deliberately
 * not resolved here — the react-core runtime half verifies the rendered DOM and refuses
 * a non-conforming view, fail closed. Both halves phrase the same directive message.
 *
 * Two rules of the page frame ride on the same rule (ADR 0169 §4), on every page element, the
 * plain `Page` included: a `summary` holds only the contract's summary components, and a page
 * element carries at most one headline figure in its static JSX. The count takes the larger
 * branch of a conditional, since only one branch renders, and stops at a nested page element,
 * which is counted on its own. A headline in a component the page renders from elsewhere is
 * out of this file's sight; the runtime half counts the rendered page.
 */
const layoutContract = {
  meta: {
    type: "problem",
    docs: { description: "Enforce the app's opted-in slot-typed layout contract (ADR 0079)." },
    schema: [
      {
        type: "object",
        properties: { contract: { type: "string" } },
        additionalProperties: false,
      },
    ],
  },
  create(context) {
    const filename = context.physicalFilename || context.filename;
    const contractId =
      context.options[0]?.contract ?? activeLayoutContract(path.dirname(filename));
    if (contractId === null || contractId === undefined) {
      return {};
    }
    const contract = LAYOUT_CONTRACTS[contractId];
    if (contract === undefined) {
      return {
        Program(node) {
          context.report({
            node,
            message:
              `Unknown layout contract "${contractId}" (${LAYOUT_CONTRACT_FILE}); ` +
              `known contracts: ${Object.keys(LAYOUT_CONTRACTS).join(", ")}.`,
          });
        },
      };
    }
    // `describe` phrases the message for what was found, so a body slot and the summary band
    // share one walk and differ only in their words.
    const checkChild = (child, allowed, describe) => {
      if (child.type === "JSXText") {
        if (child.value.trim() !== "") {
          context.report({ node: child, message: describe("raw text") });
        }
        return;
      }
      if (child.type === "JSXFragment") {
        child.children.forEach((inner) => checkChild(inner, allowed, describe));
        return;
      }
      if (child.type !== "JSXElement") {
        return; // dynamic content ({...}) is the runtime half's job
      }
      const name = jsxName(child.openingElement.name);
      if (name !== null && allowed[name] === undefined) {
        context.report({ node: child.openingElement, message: describe(`<${name}>`) });
      }
    };
    // Every page element: the governed archetypes, and the plain Page, whose body is free and
    // whose frame is not.
    const pages = new Set([...Object.keys(contract.slots), "Page"]);
    const checkSummary = (openingElement) => {
      const attribute = getJsxAttribute(openingElement, "summary");
      if (attribute === undefined || attribute.value === null) {
        return;
      }
      const describe = (found) => summaryViolationMessage(contractId, found);
      const value =
        attribute.value.type === "JSXExpressionContainer"
          ? attribute.value.expression
          : attribute.value;
      // `summary={null}` and `summary={false}` are the band left out, as the runtime renders
      // them; only a string is text.
      if (
        value.type === "TemplateLiteral" ||
        (value.type === "Literal" && typeof value.value === "string" && value.value.trim() !== "")
      ) {
        context.report({ node: attribute, message: describe("raw text") });
        return;
      }
      if (value.type === "JSXElement" || value.type === "JSXFragment") {
        checkChild(value, contract.summary.components, describe);
      }
    };
    const isHeadline = (node) => {
      if (node.type !== "JSXElement") {
        return false;
      }
      const name = jsxName(node.openingElement.name);
      if (name === null || contract.headline.components[name] === undefined) {
        return false;
      }
      const attribute = getJsxAttribute(node.openingElement, "headline");
      if (attribute === undefined) {
        return false;
      }
      // Counted only where the file itself says yes: a bare `headline` or `headline={true}`.
      // An expression -- `headline={isMain}` beside `headline={!isMain}` -- is decided at run
      // time, and the page's own count holds it there; counting it here refused code the
      // runtime accepts, and left the author an escape marker as the only way through.
      const value = attribute.value;
      return (
        value === null ||
        (value.type === "JSXExpressionContainer" &&
          value.expression.type === "Literal" &&
          value.expression.value === true)
      );
    };
    const visitorKeys = context.sourceCode.visitorKeys;
    // The most headline figures that can render at once under `node`.
    const headlines = (node, page) => {
      if (node === null || typeof node !== "object" || typeof node.type !== "string") {
        return 0;
      }
      if (node !== page && node.type === "JSXElement" && pages.has(jsxName(node.openingElement.name))) {
        return 0;
      }
      if (node.type === "ConditionalExpression") {
        return Math.max(headlines(node.consequent, page), headlines(node.alternate, page));
      }
      let total = isHeadline(node) ? 1 : 0;
      for (const key of visitorKeys[node.type] ?? []) {
        const child = node[key];
        for (const inner of Array.isArray(child) ? child : [child]) {
          total += headlines(inner, page);
        }
      }
      return total;
    };
    return {
      JSXElement(node) {
        const owner = jsxName(node.openingElement.name);
        if (owner === null) {
          return;
        }
        if (pages.has(owner)) {
          checkSummary(node.openingElement);
          const count = headlines(node, node);
          if (count > 1) {
            context.report({
              node: node.openingElement,
              message: headlineViolationMessage(contractId, `${count} figures marked headline`),
            });
          }
        }
        const slot = contract.slots[owner];
        if (slot === undefined) {
          return;
        }
        node.children.forEach((child) =>
          checkChild(child, slot.components, (found) =>
            slotViolationMessage(contractId, owner, found),
          ),
        );
      },
    };
  },
};

/**
 * react-core's identity markers: `data-terp` and every `data-terp-*` attribute (ADR 0160).
 *
 * react-core's components stamp `data-terp` on the elements they render, and two controls
 * trust the stamp: the stylesheet selects on it (`[data-terp="card"]`, ADR 0094), and the
 * runtime half of the layout contract identifies a slot's children by it (ADR 0079). So
 * `data-terp="card"` written by an app borrows Card's styling without composing Card, which
 * gets around the `style` / `className` refusal (ADR 0059), and it passes the runtime slot
 * check as a component it is not. The rest of the namespace (`data-terp-preview-pick`) is
 * react-core's too.
 *
 * Case-insensitive because the DOM lowercases an attribute name written on an HTML element:
 * measured in Chromium, `setAttribute("DATA-TERP", "card")` leaves `data-terp="card"`, which
 * `[data-terp="card"]` matches.
 */
const FRAMEWORK_MARKER_RE = /^data-terp(?:-|$)/i;
/** The same namespace as `dataset` keys: `dataset.terp`, `dataset.terpPreviewPick`. */
const FRAMEWORK_DATASET_KEY_RE = /^terp(?:[A-Z]|$)/;
/** DOM methods that write an attribute, mapped to the argument that names it. */
const ATTRIBUTE_WRITERS = new Map([
  ["setAttribute", 0],
  ["toggleAttribute", 0],
  ["setAttributeNS", 1],
]);

const frameworkMarkerMessage = (name) =>
  `${name} is one of react-core's markers, and react-core trusts them: its stylesheet selects ` +
  "on them and the runtime layout contract identifies a slot's children by them, so a marker " +
  "written in app code borrows a component's styling and passes that check without the " +
  "component. Compose the react-core component that renders it (Card, Stack, ...) instead. " +
  "A framework screen the app replaces, such as renderTerpApp({ login }), is the app's own " +
  'screen: test it by the roles and accessible names it renders (getByRole("button", ' +
  "{ name: ... })), not by the framework's markers.";

/** The static key of an object-literal property, including a literal computed key. */
function staticPropertyKey(node) {
  return node.computed ? staticString(node.key) : propertyName(node);
}

/** The key assigned through `element.dataset.<key>` or `element.dataset["<key>"]`, or null. */
function datasetKey(node) {
  if (node.type !== "MemberExpression" || memberName(node.object) !== "dataset") return null;
  return node.computed ? staticString(node.property) : node.property.name;
}

/**
 * App code never writes react-core's identity markers — in JSX, as the key of a props object
 * (an inline spread, a hoisted object, a createElement bag), through a DOM attribute writer, or
 * through `dataset`. Reading one is not a write and is left alone; so is every other data
 * attribute (`data-testid`), which an app writes for itself.
 */
const noFrameworkMarkers = {
  meta: {
    type: "problem",
    docs: { description: "Disallow writing react-core's data-terp identity markers in app code." },
    schema: [],
  },
  create(context) {
    const report = (node, name) => context.report({ node, message: frameworkMarkerMessage(name) });
    return {
      JSXAttribute(node) {
        const name = jsxName(node.name);
        if (name !== null && FRAMEWORK_MARKER_RE.test(name)) report(node, name);
      },
      Property(node) {
        // A destructuring pattern reads the key; only an object literal writes it.
        if (node.parent?.type !== "ObjectExpression") return;
        const name = staticPropertyKey(node);
        if (name !== null && FRAMEWORK_MARKER_RE.test(name)) report(node.key, name);
      },
      CallExpression(node) {
        const index = ATTRIBUTE_WRITERS.get(memberName(node.callee));
        if (index === undefined) return;
        const name = staticString(node.arguments[index]);
        if (name !== null && FRAMEWORK_MARKER_RE.test(name)) report(node, name);
      },
      AssignmentExpression(node) {
        const key = datasetKey(node.left);
        if (key !== null && FRAMEWORK_DATASET_KEY_RE.test(key)) report(node.left, `dataset.${key}`);
      },
    };
  },
};

// Stryker's own comment (`// Stryker disable next-line <mutators>: <reason>`, `disable all`, or a
// block of them) takes lines out of frontend-diff-mutation's question (ADR 0232), so a mutant
// there can never survive. Read from real comment tokens, as the markers are, so the words in a
// string are not a comment; matched without regard to case, a little wider than Stryker's own.
const STRYKER_DISABLE = /stryker\s+disable/i;
// The one form a marker may excuse: Stryker's directive for the next line alone, as Stryker
// reads it. Any other disable holds until a `restore` or the end of the file, lines later
// changes write included, where a marker is counted once: no marker excuses it.
const STRYKER_NEXT_LINE = /^\s?Stryker disable next-line [a-zA-Z, ]+/;

const noMutationPragmas = {
  meta: {
    type: "problem",
    docs: { description: "Refuse Stryker's disable comment unless a person says why." },
    schema: [],
    messages: {
      pragma:
        "A Stryker disable comment takes this line out of the frontend-diff-mutation check's " +
        "question, so a mutant there can never survive. Write the test that tells the two " +
        "apart, or write the line once so the two are not two ways of saying one thing. Only " +
        "where neither is possible may a person keep it, with " +
        "`// terp-allow-no-mutation-pragmas: <why the two are equivalent>` on its line or the " +
        "line above, counted in escape-hatch-budget.json (terp guide testing). Never an " +
        "agent's call.",
      // Not waivable: suppressibleRuleName keeps it whatever marker sits above it.
      region:
        "A Stryker disable comment without `next-line` takes every line below it out of the " +
        "frontend-diff-mutation check until a `restore` or the end of the file, lines later " +
        "changes write included, so no marker can count it and none excuses it. Write the " +
        "test that tells each mutant apart; only for an equivalent mutant no rewrite removes " +
        "may a person write `// Stryker disable next-line <mutator>: <why>` above its one " +
        "line, with `// terp-allow-no-mutation-pragmas: <why the two are equivalent>` " +
        "(terp guide testing).",
    },
  },
  create(context) {
    return {
      Program() {
        for (const comment of context.sourceCode.getAllComments()) {
          String(comment.value)
            .split(/\r?\n/)
            .forEach((text, offset) => {
              if (!STRYKER_DISABLE.test(text)) {
                return;
              }
              context.report({
                loc: {
                  line: comment.loc.start.line + offset,
                  column: offset === 0 ? comment.loc.start.column : 0,
                },
                messageId: STRYKER_NEXT_LINE.test(text) ? "pragma" : "region",
              });
            });
        }
      },
    };
  },
};

const terpPlugin = {
  rules: {
    "locale-catalogs-complete": localeCatalogsComplete,
    "layout-contract": layoutContract,
    "no-inline-styling": moduleClassNames,
    "no-style-imports": moduleImports,
    "no-cross-module-imports": noCrossModuleImports,
    "no-dom-html-injection": noDomHtmlInjection,
    "no-eval": noEval,
    "no-framework-markers": noFrameworkMarkers,
    "no-mutation-pragmas": noMutationPragmas,
    "no-untranslated-ui": noUntranslatedUi,
    "no-unsafe-href": noUnsafeHref,
    "no-unsafe-target-blank": noUnsafeTargetBlank,
    "timestamp-inputs-carry-their-offset": timestampInputsCarryTheirOffset,
    "token-contrast": tokenContrast,
  },
};

const clipboardMessage =
  "navigator.clipboard is absent outside a secure context and lib.dom types it as always " +
  "present, so on an http origin this is a property access on undefined -- a SYNCHRONOUS " +
  "TypeError that no .catch and no try around an await ever sees. Use copyText or " +
  "useCopyToClipboard from @terpjs/react-core, which feature-detect, fall back, and " +
  "report a refusal instead of failing silently.";
const randomUuidMessage =
  "crypto.randomUUID exists only in a secure context and lib.dom declares it "
  + "unconditionally, so on an http origin this is a call on undefined -- a SYNCHRONOUS "
  + "TypeError that type-checks cleanly and never fires on localhost, so no test sees it. "
  + "Use randomUuid from @terpjs/react-core, which falls back to crypto.getRandomValues "
  + "(not secure-context-gated) for the same entropy.";
const localDateTimeMessage =
  'A type="datetime-local" input sends a wall time with no UTC offset, which names no instant, ' +
  "and the API refuses one for a timestamp with a 422 (ADR 0206). Use DateTimeInput from " +
  "@terpjs/react-core, which shows the time in the person's zone and sends the instant it " +
  "names with that zone's offset.";
const deepImportMessage =
  "Import from the package root (@terpjs/react-core, @terpjs/contract), not its internals.";
const styleImportMessage =
  "Use a sibling CSS Module for a component's own layout, default-imported: " +
  `import styles from "./Board.module.css". Any other stylesheet is refused, a library's ` +
  "included: only the bootstrap imports global ones, and only the token pipeline's three " +
  "(@terpjs/contract/tokens.css, ./house-style.css, ./theme.css).";
const dynamicStyleImportMessage =
  "A stylesheet loaded through import() or import.meta.glob is a stylesheet import like any " +
  "other. A component's own layout is a static default import of its sibling CSS Module: " +
  `import styles from "./Board.module.css".`;

/**
 * The stylesheet extensions the boundary refuses, read off `BOUNDARY_SPEC.styleImportPatterns`
 * (`*.css` -> `css`), so every spelling below refuses exactly the declared set.
 */
const STYLESHEET_EXTENSIONS = [
  ...new Set(
    BOUNDARY_SPEC.styleImportPatterns.map(
      (pattern) => pattern.replace(/\?\*$/, "").match(/\.([a-z]+)$/)[1],
    ),
  ),
];
const STYLESHEET_ALTERNATION = STYLESHEET_EXTENSIONS.join("|");

/** `s` with every regular-expression metacharacter escaped, for an exact match. */
function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * The `no-restricted-syntax` realisation of the BOUNDARY_SPEC families, each entry tagged
 * with the catalog rule it realises (`catalog/frontend/<rule>.json`) so
 * a reported message stays attributable to its catalog rule id (see
 * {@link catalogRuleId}). {@link restrictedSyntax} strips the tag for the ESLint config.
 */
function restrictedSyntaxWithCatalogIds() {
  const rawElements = Object.entries(BOUNDARY_SPEC.restrictedElements).map(([element, use]) => {
    const guidance = BOUNDARY_SPEC.restrictedElementGuidance?.[element];
    return {
      catalogId: "frontend/token-styled-elements",
      selector: `JSXOpeningElement[name.name='${element}']`,
      message:
        `Use ${use} from @terpjs/react-core, not a raw <${element}>.` +
        (guidance === undefined ? "" : ` ${guidance}`),
    };
  });
  const rawAttributes = BOUNDARY_SPEC.restrictedAttributes.filter((attribute) => attribute !== "className").map((attribute) => ({
    catalogId: "frontend/no-inline-styling",
    selector: `JSXAttribute[name.name='${attribute}']`,
    message:
      `The ${attribute} attribute is forbidden in app source; layout comes from the ` +
      "react-core components (Stack, Page, ...) and styling from the design tokens. A layout " +
      'a component owns goes in its sibling CSS Module: import styles from "./Board.module.css" ' +
      "and className={styles.board} on a native element.",
  }));
  const inAppAnchors = BOUNDARY_SPEC.restrictInAppAnchors
    ? [
        {
          catalogId: "frontend/router-links",
          selector:
            "JSXOpeningElement[name.name='a'] JSXAttribute[name.name='href'][value.value=/^\\u002F/]",
          message:
            'An in-app <a href="/..."> bypasses the router (full reload, no role-aware guard); ' +
            "use the stack's Link.",
        },
        {
          catalogId: "frontend/router-links",
          selector:
            "JSXOpeningElement[name.name='a'] JSXAttribute[name.name='href'][value.expression.value=/^\\u002F/]",
          message:
            'An in-app <a href="/..."> bypasses the router (full reload, no role-aware guard); ' +
            "use the stack's Link.",
        },
        {
          catalogId: "frontend/router-links",
          selector:
            "JSXOpeningElement[name.name='a'] JSXAttribute[name.name='href'] TemplateLiteral[quasis.0.value.raw=/^\\u002F/]",
          message:
            'An in-app <a href="/..."> bypasses the router (full reload, no role-aware guard); ' +
            "use the stack's Link.",
        },
      ]
    : [];
  const rawClipboard = BOUNDARY_SPEC.restrictRawClipboard
    ? [
        {
          // Any ACCESS, not just a call: `navigator.clipboard.writeText(...)` throws on
          // the property lookup, so `const c = navigator.clipboard` is the same defect
          // one line earlier. Matching the member expression covers both, and covers
          // `readText` and anything else the API grows without naming methods here.
          catalogId: "frontend/no-raw-clipboard",
          selector:
            "MemberExpression[object.name='navigator'][property.name='clipboard'], MemberExpression[object.name='navigator'][computed=true][property.value='clipboard'], MemberExpression[object.type='MemberExpression'][object.object.name=/^(window|globalThis)$/][object.property.name='navigator'][property.name='clipboard'], MemberExpression[object.type='MemberExpression'][object.object.name=/^(window|globalThis)$/][object.computed=true][object.property.value='navigator'][property.name='clipboard']",
          message: clipboardMessage,
        },
        {
          // The destructuring spelling, which no member-expression selector reaches:
          // `const { clipboard } = navigator` binds the same undefined under a new name.
          catalogId: "frontend/no-raw-clipboard",
          selector:
            "VariableDeclarator[init.name='navigator'] ObjectPattern > Property[key.name='clipboard'], VariableDeclarator[init.type='MemberExpression'][init.property.name='navigator'] ObjectPattern > Property[key.name='clipboard']",
          message: clipboardMessage,
        },
      ]
    : [];
  const rawRandomUuid = BOUNDARY_SPEC.restrictRawRandomUuid
    ? [
        {
          // Any ACCESS, like the clipboard rule beside it and for the same reason:
          // `const gen = crypto.randomUUID` binds the same undefined one line before the
          // call that throws on it.
          catalogId: "frontend/no-raw-random-uuid",
          selector:
            "MemberExpression[object.name='crypto'][property.name='randomUUID'], MemberExpression[object.name='crypto'][computed=true][property.value='randomUUID'], MemberExpression[object.type='MemberExpression'][object.object.name=/^(window|globalThis|self)$/][object.property.name='crypto'][property.name='randomUUID'], MemberExpression[object.type='MemberExpression'][object.object.name=/^(window|globalThis|self)$/][object.computed=true][object.property.value='crypto'][property.name='randomUUID']",
          message: randomUuidMessage,
        },
        {
          // The destructuring spelling, which no member-expression selector reaches.
          catalogId: "frontend/no-raw-random-uuid",
          selector:
            "VariableDeclarator[init.name='crypto'] ObjectPattern > Property[key.name='randomUUID'], VariableDeclarator[init.type='MemberExpression'][init.property.name='crypto'] ObjectPattern > Property[key.name='randomUUID']",
          message: randomUuidMessage,
        },
      ]
    : [];
  // A stylesheet reached without an import declaration, which no-restricted-imports never
  // sees: `import("lib/style.css")`, `import(`./themes/${name}.css`)`, and a Vite
  // `import.meta.glob` whose pattern names a stylesheet (a string, or a string in the array
  // form; a negated `!` pattern excludes files and is left alone). Any letter case, as the
  // static patterns match.
  const stylesheetSpecifier = `/\\.(?:${STYLESHEET_ALTERNATION})(?:\\?.*)?$/i`;
  const stylesheetGlob = `/^(?!!).*(?:\\.|[{,])(?:${STYLESHEET_ALTERNATION})(?:$|[?,}])/i`;
  const importMetaGlob =
    "CallExpression[callee.type='MemberExpression'][callee.object.type='MetaProperty']" +
    "[callee.object.meta.name='import'][callee.object.property.name='meta']" +
    "[callee.property.name='glob']";
  const dynamicStyleImports = [
    {
      catalogId: "frontend/no-style-imports",
      selector:
        `ImportExpression[source.type='Literal'][source.value=${stylesheetSpecifier}], ` +
        `ImportExpression > TemplateLiteral > TemplateElement[tail=true][value.raw=${stylesheetSpecifier}]`,
      message: dynamicStyleImportMessage,
    },
    {
      catalogId: "frontend/no-style-imports",
      selector:
        `${importMetaGlob}[arguments.0.type='Literal'][arguments.0.value=${stylesheetGlob}], ` +
        `${importMetaGlob} > ArrayExpression > Literal[value=${stylesheetGlob}]`,
      message: dynamicStyleImportMessage,
    },
  ];
  return [
    ...rawElements,
    ...rawAttributes,
    ...inAppAnchors,
    ...rawClipboard,
    ...rawRandomUuid,
    ...dynamicStyleImports,
    {
      catalogId: "frontend/no-dom-html-injection",
      selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
      message: "dangerouslySetInnerHTML is forbidden (XSS); render text or use an allowlisted sanitizer.",
    },
    {
      catalogId: "frontend/no-inline-styling",
      selector: "Literal[value=/#[0-9a-fA-F]{3,8}/]",
      message: "Use a design token (var(--color-...)), not a hardcoded colour that bypasses the theme.",
    },
    {
      catalogId: "frontend/generated-client-only",
      selector:
        "CallExpression[callee.type='MemberExpression'][callee.object.name=/^(window|globalThis)$/][callee.property.name='fetch'], CallExpression[callee.type='MemberExpression'][callee.object.name=/^(window|globalThis)$/][callee.computed=true][callee.property.value='fetch']",
      message: generatedClientMessage,
    },
    {
      catalogId: "frontend/generated-client-only",
      selector:
        "NewExpression[callee.name=/^(XMLHttpRequest|WebSocket|EventSource)$/], NewExpression[callee.type='MemberExpression'][callee.object.name=/^(window|globalThis)$/][callee.property.name=/^(XMLHttpRequest|WebSocket|EventSource)$/], NewExpression[callee.type='MemberExpression'][callee.object.name=/^(window|globalThis)$/][callee.computed=true][callee.property.value=/^(XMLHttpRequest|WebSocket|EventSource)$/]",
      message: generatedClientMessage,
    },
    {
      catalogId: "frontend/generated-client-only",
      selector:
        "CallExpression[callee.type='MemberExpression'][callee.object.name='navigator'][callee.property.name='sendBeacon']",
      message: generatedClientMessage,
    },
    {
      catalogId: "frontend/generated-client-only",
      selector:
        "CallExpression[callee.type='MemberExpression'][callee.object.type='MemberExpression'][callee.object.object.name=/^(window|globalThis)$/][callee.object.property.name='navigator'][callee.property.name='sendBeacon'], CallExpression[callee.type='MemberExpression'][callee.object.type='MemberExpression'][callee.object.object.name=/^(window|globalThis)$/][callee.object.property.name='navigator'][callee.computed=true][callee.property.value='sendBeacon'], CallExpression[callee.type='MemberExpression'][callee.object.type='MemberExpression'][callee.object.object.name=/^(window|globalThis)$/][callee.object.computed=true][callee.object.property.value='navigator'][callee.property.name='sendBeacon'], CallExpression[callee.type='MemberExpression'][callee.object.type='MemberExpression'][callee.object.object.name=/^(window|globalThis)$/][callee.object.computed=true][callee.object.property.value='navigator'][callee.computed=true][callee.property.value='sendBeacon']",
      message: generatedClientMessage,
    },
  ];
}

function restrictedSyntax() {
  return restrictedSyntaxWithCatalogIds().map(({ selector, message }) => ({ selector, message }));
}

/** Exact `no-restricted-syntax` message -> Terp Standard catalog id (built from one source). */
const CATALOG_ID_BY_SYNTAX_MESSAGE = new Map(
  restrictedSyntaxWithCatalogIds().map((entry) => [entry.message, entry.catalogId]),
);

/**
 * The catalog rule id (`frontend/<rule>`, per `catalog/frontend/`) a
 * reported ESLint message realises, or null for a message outside the boundary. This is the
 * adapter's published `reported_as -> catalog id` mapping: several catalog rules share a core
 * ESLint rule id (`no-restricted-syntax` / `no-restricted-imports` / `no-restricted-globals`),
 * so the conformance contract — and the corpus harness — attributes findings through this
 * function, never through the raw ESLint rule id.
 */
export function catalogRuleId(message) {
  const ruleId = String(message.ruleId ?? "");
  const text = String(message.message ?? "");
  if (ruleId.startsWith("terp/")) {
    return `frontend/${ruleId.slice("terp/".length)}`;
  }
  if (ruleId === "no-restricted-globals") {
    return "frontend/generated-client-only";
  }
  if (ruleId === "no-restricted-syntax") {
    return CATALOG_ID_BY_SYNTAX_MESSAGE.get(text) ?? null;
  }
  if (ruleId === "no-restricted-imports") {
    // ESLint prefixes the configured pattern message with its own preamble.
    if (text.includes(styleImportMessage)) {
      return "frontend/no-style-imports";
    }
    if (text.includes(deepImportMessage)) {
      return "frontend/no-deep-imports";
    }
    return null;
  }
  return null;
}

/**
 * Every Terp Standard catalog rule id (`frontend/<rule>`) this adapter evaluates, sorted:
 * the named `terp/*` plugin rules, `terp/escape-hatch` (emitted by the suppression
 * processor), the tagged `no-restricted-syntax` families, and the catalog rules realised
 * through `no-restricted-globals` / `no-restricted-imports`. This is the evaluated-rule
 * inventory a boundary lint run publishes in its findings envelope (see ./findings.js):
 * a consumer joining findings to the catalog reads the inventory from the run itself, so
 * a per-rule "pass" can never be claimed for a rule this adapter never ran (fail closed
 * under version skew). Parity with `catalog/frontend/` is locked by findings.test.js.
 */
export function catalogRuleIds() {
  return [
    ...new Set([
      ...Object.keys(terpPlugin.rules).map((rule) => `frontend/${rule}`),
      "frontend/escape-hatch",
      ...restrictedSyntaxWithCatalogIds().map((entry) => entry.catalogId),
      "frontend/generated-client-only",
      "frontend/no-deep-imports",
      "frontend/no-style-imports",
    ]),
  ].sort();
}

/** The marker name a message answers to: its catalog rule name, or null when unwaivable.
 *
 * Suppression attributes markers exactly the way findings are attributed — through
 * {@link catalogRuleId} — so a marker names the catalog rule
 * (`terp-allow-token-styled-elements`). One marker therefore covers every detection
 * path of its rule and cannot waive a sibling rule that shares a core lint id.
 * A message outside the boundary is not waivable by the terp escape hatch at all, and
 * `frontend/escape-hatch` itself is excluded: governance cannot be waived by the
 * mechanism it governs (the catalog entry declares no opt_out).
 */
function suppressibleRuleName(message) {
  const id = catalogRuleId(message);
  // A marker on an import governs that edge, never every CSS line behind it.
  // Nor does one excuse a Stryker disable that holds past its next line (no-mutation-pragmas).
  if (id === null || id === "frontend/escape-hatch" ||
      (id === "frontend/no-style-imports" && message.messageId === "stylesheetContent") ||
      (id === "frontend/no-mutation-pragmas" && message.messageId === "region")) {
    return null;
  }
  return id.slice("frontend/".length);
}

/** Marker names the escape hatch recognises: exactly the catalog rule names. */
export function knownMarkerNames() {
  return new Set(
    catalogRuleIds()
      .filter((id) => id !== "frontend/escape-hatch")
      .map((id) => id.slice("frontend/".length)),
  );
}

const MARKER_RE = () =>
  new RegExp(`${BOUNDARY_SPEC.allowMarkerPrefix}([a-z0-9-]+)(?::[ \\t]*(.*?))?\\s*(?:\\*+\\/\\s*}?)?\\s*$`);

/**
 * Every escape-hatch marker in *text*: `{ line, rule, reason }` (reason null =
 * unjustified). Markers are read from real COMMENT tokens only — the text is
 * parsed (TSX) and markers are extracted from the comment list, so marker-shaped
 * text inside a string or template literal neither suppresses nor counts. A file
 * that fails to parse yields no markers (fail closed: nothing is waived; the
 * parse error itself is already reported by the lint run).
 */
export function parseAllowMarkers(text) {
  const source = String(text);
  if (!source.includes(BOUNDARY_SPEC.allowMarkerPrefix)) {
    return [];
  }
  let comments = null;
  for (const jsx of [true, false]) {
    try {
      const { ast } = tseslint.parser.parseForESLint(source, {
        comment: true,
        loc: true,
        range: true,
        tokens: false,
        ecmaFeatures: { jsx },
      });
      comments = ast.comments ?? [];
      break;
    } catch {
      // Retry without JSX (a .ts file whose generics are not valid JSX), else fail closed.
    }
  }
  if (comments === null) {
    return [];
  }
  const markers = [];
  const pattern = MARKER_RE();
  for (const comment of comments) {
    const lines = String(comment.value).split(/\r?\n/);
    lines.forEach((lineText, offset) => {
      if (!lineText.includes(BOUNDARY_SPEC.allowMarkerPrefix)) {
        return;
      }
      const match = pattern.exec(lineText);
      if (match) {
        const reason = match[2]?.trim();
        markers.push({
          line: comment.loc.start.line + offset,
          rule: match[1],
          reason: reason ? reason : null,
        });
      }
    });
  }
  return markers.sort((a, b) => a.line - b.line);
}

/**
 * Apply the governed escape hatch to a lint result (the frontend analog of the backend's
 * justified `# arch-allow-<rule>: <reason>` suppressions): a marker with a reason, on the
 * violating line or the line immediately above, suppresses that rule there. The marker names
 * the CATALOG rule (see {@link suppressibleRuleName}), so `catalog/frontend/<rule>.json`'s
 * `opt_out` spelling is the one that works — for every detection path of the rule at once.
 * An unjustified marker (no reason) is itself reported — never silently honoured — and so
 * is a marker naming no governed rule (a typo, a stale name, or a pre-0.6.0 core-id
 * spelling can never be budgeted into legitimacy). Marker counts are governed by the
 * budget ratchet (./budget.js), so opt-outs stay visible, greppable, and can only shrink.
 */
export function suppressWithMarkers(messages, text) {
  const markers = parseAllowMarkers(text);
  const known = knownMarkerNames();
  const justified = markers.filter((marker) => marker.reason !== null);
  const kept = messages.filter((message) => {
    const name = suppressibleRuleName(message);
    if (name === null) {
      return true; // not a waivable boundary finding
    }
    return !justified.some(
      (marker) =>
        marker.rule === name &&
        (marker.line === message.line || marker.line === message.line - 1),
    );
  });
  const problems = markers
    .filter((marker) => marker.reason === null || !known.has(marker.rule))
    .map((marker) => ({
      ruleId: "terp/escape-hatch",
      severity: 2,
      line: marker.line,
      column: 1,
      message: !known.has(marker.rule)
        ? `"${BOUNDARY_SPEC.allowMarkerPrefix}${marker.rule}" names no rule with a ` +
          "governed opt-out; markers name the Terp Standard catalog rule " +
          '(e.g. "terp-allow-token-styled-elements"). Remove or fix the marker.'
        : "An escape-hatch marker needs a justification: " +
          `"${BOUNDARY_SPEC.allowMarkerPrefix}${marker.rule}: <reason>". ` +
          "An unjustified marker is reported, never silently honoured.",
    }));
  return [...kept, ...problems];
}

/**
 * The escape-hatch processor: lints the file as-is (one virtual block), then filters the
 * messages through {@link suppressWithMarkers} so a justified marker suppresses its violation
 * and an unjustified marker becomes one.
 */
function escapeHatchProcessor() {
  const sources = new Map();
  return {
    meta: { name: "terp-escape-hatch" },
    preprocess(text, filename) {
      sources.set(filename, text);
      return [{ text, filename: `0${path.extname(filename)}` }];
    },
    postprocess(messageLists, filename) {
      const text = sources.get(filename) ?? "";
      sources.delete(filename);
      return suppressWithMarkers(messageLists.flat(), text);
    },
  };
}

/**
 * The generic import rule checks path spelling. A sibling CSS Module passes through to
 * moduleImports, which checks its binding and file contents. Only the bootstrap adds
 * the three exact global token imports. Other stylesheet extensions match in any case.
 */
function restrictedImports(allowedStylesheets = []) {
  const anyCase = (extension) =>
    [...extension].map((letter) => `[${letter.toLowerCase()}${letter.toUpperCase()}]`).join("");
  const allowed = [localModuleSource, ...allowedStylesheets.map(escapeRegExp)];
  const stylesheets = {
    regex: `^(?!(?:${allowed.join("|")})$).*\\.(?:${STYLESHEET_EXTENSIONS.map(anyCase).join("|")})(?:\\?.*)?$`,
    caseSensitive: true,
  };
  return [
    "error",
    {
      patterns: [
        {
          group: BOUNDARY_SPEC.internalImportPatterns,
          message: deepImportMessage,
        },
        { ...stylesheets, message: styleImportMessage },
      ],
    },
  ];
}

/**
 * The Terp frontend boundary config (an ESLint flat-config array) over all app-authored source.
 * Spread it into a repo's `eslint.config.js`:
 *
 *   import terpBoundaries from "@terpjs/eslint-boundaries";
 *   export default [{ ignores: ["dist/**", "src/api/**"] }, ...terpBoundaries];
 *
 * One block holds every rule, over every file under `src/` (ADR 0175). It used to be two, and
 * the structural and security rules sat in the second, scoped to `modules/`: a component beside
 * the modules carried a stylesheet, `style`, `className`, a raw element and `eval` with no
 * finding, and a module imported it. The bootstrap block after it widens one thing only.
 */
export function terpBoundaries() {
  return [
    {
      files: BOUNDARY_SPEC.appFiles,
      processor: escapeHatchProcessor(),
    },
    {
      files: BOUNDARY_SPEC.appFiles,
      // Inline `eslint-disable` comments are inert in app source; the justified
      // `terp-allow-*` marker (budget-governed) is the *only* escape hatch (ADR 0059).
      linterOptions: { noInlineConfig: true },
      languageOptions: {
        parser: tseslint.parser,
        parserOptions: { ecmaFeatures: { jsx: true }, sourceType: "module" },
      },
      plugins: { terp: terpPlugin },
      rules: {
        "terp/locale-catalogs-complete": "error",
        "terp/no-framework-markers": "error",
        "terp/no-untranslated-ui": "error",
        "terp/layout-contract": "error",
        "terp/no-inline-styling": "error",
        "terp/no-style-imports": "error",
        "terp/token-contrast": "error",
        "terp/no-cross-module-imports": "error",
        "terp/no-dom-html-injection": "error",
        "terp/no-eval": "error",
        "terp/no-mutation-pragmas": "error",
        "terp/no-unsafe-href": "error",
        "terp/no-unsafe-target-blank": "error",
        ...(BOUNDARY_SPEC.restrictLocalDateTimeInput
          ? { "terp/timestamp-inputs-carry-their-offset": "error" }
          : {}),
        "no-restricted-syntax": ["error", ...restrictedSyntax()],
        "no-restricted-globals": [
          "error",
          ...BOUNDARY_SPEC.restrictedGlobals.map((name) => ({
            name,
            message: generatedClientMessage,
          })),
        ],
        "no-restricted-imports": restrictedImports(),
      },
    },
    {
      // The bootstrap loads the token pipeline, which is three stylesheets, and nothing else
      // changes for it: it is held to every other rule like any app file. It is the app's own
      // src/main.tsx and no other: `**/src/main.tsx` alone also matches a main.tsx a module
      // nests under a src/ of its own, so those are ignored here and keep the full refusal.
      files: BOUNDARY_SPEC.bootstrapFiles,
      ignores: ["**/modules/**", "**/src/**/src/**"],
      rules: {
        "no-restricted-imports": restrictedImports(BOUNDARY_SPEC.bootstrapStylesheets),
      },
    },
  ];
}

export { LAYOUT_CONTRACTS, LAYOUT_CONTRACT_FILE, slotViolationMessage } from "./layouts.js";
export { BOUNDARY_SPEC };
export default terpBoundaries();
