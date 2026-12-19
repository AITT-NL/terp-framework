/**
 * Locale catalogs written in code, as `terp/no-untranslated-ui` reads them.
 *
 * The rule reports a literal under a property name that is text on some component. A locale
 * catalog has such literals but holds no copy. Its `label` names the language in that
 * language, as the language picker shows it. Its `strings` and `messages` are the framework's
 * and the app's copy, already translated. The names that clash are `label` and five framework
 * strings named like a component's text property: `clearSelection`, `loading`, `moreActions`,
 * `errorTitle` and `description`.
 *
 * This module says which object literals are catalogs. Only an explicit sign makes one, because
 * the shape is not enough: a DataView's `strings` override is copy under those same names. An
 * object literal is a catalog, a catalog's strings, or a set of catalogs by locale code when one
 * of these holds:
 *   - Its type says so. The type is @terpjs/react-core's `LocaleCatalog` or `TerpStrings`, also
 *     inside `Partial`, `Readonly` or `Required`, `Record<string, LocaleCatalog>`, or
 *     `AppI18nDeclaration`, whose `locales` are catalogs. It is written on the const the
 *     literal initialises, or with `satisfies` or `as`.
 *   - It is passed where react-core takes catalogs, directly or through a const of the same
 *     file: either argument of `defineAppLocales` (the declaration's `locales`, and the
 *     framework catalogs), the `locales` option of `renderTerpApp`, or the `locales` prop of
 *     `LocaleProvider`.
 *   - It spreads react-core's `LOCALE_NL` or `LOCALE_EN`, which makes it a catalog, or their
 *     `strings`, which makes it a catalog's strings.
 * In a catalog, only `label`, `strings` and `messages` are read as translation. Any other
 * property with a text name is still reported.
 */

const REACT_CORE = "@terpjs/react-core";
const BUILT_IN_CATALOGS = new Set(["LOCALE_EN", "LOCALE_NL"]);
const CATALOG_FIELDS = new Set(["label", "strings", "messages", "allowIdentical"]);
const WRAPPERS = new Set(["TSAsExpression", "TSSatisfiesExpression", "TSNonNullExpression", "TypeCastExpression"]);
const UTILITY_TYPES = new Set(["Partial", "Readonly", "Required"]);
// How many steps a value is followed through to where it is used. A step is a const's read or
// an enclosing literal, so this is four levels of consts. Each query also visits a node at most
// once, so a const read in many places stays linear.
const MAX_DEPTH = 8;

function keyName(property) {
  if (property?.type !== "Property" || property.computed) return null;
  if (property.key.type === "Identifier") return property.key.name;
  return typeof property.key.value === "string" ? property.key.value : null;
}

function unwrap(node) {
  let current = node;
  while (current && WRAPPERS.has(current.type)) current = current.expression;
  return current;
}

/** The variable *name* resolves to where *node* is, or null. */
function variableOf(context, node, name) {
  for (let scope = context.sourceCode.getScope(node); scope; scope = scope.upper) {
    const variable = scope.set.get(name);
    if (variable) return variable;
  }
  return null;
}

/**
 * Return what *name* is bound to at *node*, when it is imported from react-core: `{ imported }`
 * for a named import, `{ namespace: true }` for `import * as`. Otherwise return null.
 */
function reactCoreImport(context, node, name) {
  const definition = variableOf(context, node, name)?.defs[0];
  if (definition?.type !== "ImportBinding" || definition.parent.source.value !== REACT_CORE) return null;
  const specifier = definition.node;
  if (specifier.type === "ImportNamespaceSpecifier") return { namespace: true };
  if (specifier.type !== "ImportSpecifier") return null;
  return { imported: specifier.imported.name ?? specifier.imported.value };
}

/** The react-core export that *node* names, by its import or through a namespace, or null. */
function reactCoreName(context, node) {
  const value = unwrap(node);
  if (value?.type === "Identifier" || value?.type === "JSXIdentifier") {
    return reactCoreImport(context, value, value.name)?.imported ?? null;
  }
  let object = null;
  let property = null;
  if (value?.type === "MemberExpression" && !value.computed) [object, property] = [value.object, value.property];
  else if (value?.type === "TSQualifiedName") [object, property] = [value.left, value.right];
  else if (value?.type === "JSXMemberExpression") [object, property] = [value.object, value.property];
  if (!["Identifier", "JSXIdentifier"].includes(object?.type)) return null;
  return reactCoreImport(context, object, object.name)?.namespace ? property.name : null;
}

/** True when *identifier* names TypeScript's own type: no declaration or import shadows it. */
function isGlobalType(context, identifier) {
  const variable = variableOf(context, identifier, identifier.name);
  return variable === null || variable.defs.length === 0;
}

/** What a type says a value is: "catalog", "strings", "catalogs", "declaration", or null. */
function typeRole(context, type) {
  if (type?.type !== "TSTypeReference") return null;
  const name = reactCoreName(context, type.typeName);
  if (name === "LocaleCatalog") return "catalog";
  if (name === "TerpStrings") return "strings";
  if (name === "AppI18nDeclaration") return "declaration";
  if (type.typeName.type !== "Identifier" || !isGlobalType(context, type.typeName)) return null;
  const params = (type.typeArguments ?? type.typeParameters)?.params ?? [];
  if (UTILITY_TYPES.has(type.typeName.name) && params.length === 1) return typeRole(context, params[0]);
  if (type.typeName.name === "Record" && params.length === 2 && typeRole(context, params[1]) === "catalog") {
    return "catalogs";
  }
  return null;
}

/**
 * What the value at *node* is, from where it stands. The result is "catalogs" (by locale
 * code), "catalog", "strings", "messages", "declaration" (`defineAppLocales`' first argument),
 * "options" (`renderTerpApp`'s), or null.
 */
function roleAt(context, node, depth, seen) {
  // A node seen before in this query answered null, or is one this query is still answering.
  if (depth > MAX_DEPTH || seen.has(node)) return null;
  seen.add(node);
  let child = node;
  let parent = node.parent;
  // A type given with `as` or `satisfies` says what the value is; `as const` and `!` do not.
  while (parent && WRAPPERS.has(parent.type) && parent.expression === child) {
    const role = parent.typeAnnotation ? typeRole(context, parent.typeAnnotation) : null;
    if (role !== null) return role;
    child = parent;
    parent = parent.parent;
  }
  switch (parent?.type) {
    case "VariableDeclarator": {
      if (parent.init !== child || parent.id.type !== "Identifier") return null;
      if (parent.id.typeAnnotation) return typeRole(context, parent.id.typeAnnotation.typeAnnotation);
      // A const with no type is what the places that read it take it as.
      for (const variable of context.sourceCode.getDeclaredVariables(parent)) {
        for (const reference of variable.references) {
          if (!reference.isRead()) continue;
          const role = roleAt(context, reference.identifier, depth + 1, seen);
          if (role !== null) return role;
        }
      }
      return null;
    }
    case "Property": {
      if (parent.value !== child || parent.parent?.type !== "ObjectExpression") return null;
      const outer = objectRole(context, parent.parent, depth + 1, seen);
      const key = keyName(parent);
      if (outer === "catalogs") return "catalog";
      if (outer === "catalog" && (key === "strings" || key === "messages")) return key;
      if ((outer === "options" || outer === "declaration") && key === "locales") return "catalogs";
      return null;
    }
    case "SpreadElement":
      // A value spread into a catalog is a catalog, and one spread into strings is strings.
      return parent.parent?.type === "ObjectExpression" ? objectRole(context, parent.parent, depth + 1, seen) : null;
    case "CallExpression": {
      const callee = reactCoreName(context, parent.callee);
      if (callee === "defineAppLocales" && parent.arguments[0] === child) return "declaration";
      if (callee === "defineAppLocales" && parent.arguments[1] === child) return "catalogs";
      if (callee === "renderTerpApp" && parent.arguments[0] === child) return "options";
      return null;
    }
    case "JSXExpressionContainer": {
      const attribute = parent.parent;
      return attribute?.type === "JSXAttribute" &&
        attribute.name.type === "JSXIdentifier" &&
        attribute.name.name === "locales" &&
        reactCoreName(context, attribute.parent.name) === "LocaleProvider"
        ? "catalogs"
        : null;
    }
    default:
      return null;
  }
}

/** What the object literal *object* is: the built-in catalog it spreads, else where it stands. */
function objectRole(context, object, depth, seen) {
  for (const entry of object.properties) {
    if (entry.type !== "SpreadElement") continue;
    const spread = unwrap(entry.argument);
    if (BUILT_IN_CATALOGS.has(reactCoreName(context, spread))) return "catalog";
    if (
      spread?.type === "MemberExpression" &&
      !spread.computed &&
      spread.property.type === "Identifier" &&
      spread.property.name === "strings" &&
      BUILT_IN_CATALOGS.has(reactCoreName(context, spread.object))
    ) {
      return "strings";
    }
  }
  return roleAt(context, object, depth, seen);
}

/** True when *property*, a property of an object literal, is a locale catalog's own text. */
export function isLocaleCatalogText(context, property) {
  if (property.parent?.type !== "ObjectExpression") return false;
  const role = objectRole(context, property.parent, 0, new Set());
  if (role === "strings" || role === "messages") return true;
  return role === "catalog" && keyName(property) === "label";
}

/**
 * True when *property* is where a catalog's label or strings would be, in an object literal that
 * nothing marks as a catalog. That is a literal whose keys are all a catalog's and include
 * `strings`, or the `strings` of one. The rule's report then says how to mark it.
 */
export function looksLikeLocaleCatalog(property) {
  const shaped = (object) =>
    object?.type === "ObjectExpression" &&
    object.properties.some((entry) => keyName(entry) === "strings") &&
    object.properties.every((entry) => entry.type === "SpreadElement" || CATALOG_FIELDS.has(keyName(entry)));
  const object = property.parent;
  if (shaped(object)) return keyName(property) === "label";
  let value = object;
  while (value.parent && WRAPPERS.has(value.parent.type)) value = value.parent;
  const holder = value.parent;
  return holder?.type === "Property" && holder.value === value && keyName(holder) === "strings" && shaped(holder.parent);
}
