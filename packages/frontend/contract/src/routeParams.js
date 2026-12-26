/** Shared by the Node generator and browser adapters. Values stay URL text. */
const patterns = {
  uuid: /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
  integer: /^(?:0|-?[1-9][0-9]*)$/,
  slug: /^[a-zA-Z0-9]+(?:[-_][a-zA-Z0-9]+)*$/,
  string: /^[\s\S]+$/,
};

export function paramNamesOf(path) {
  return [...path.matchAll(/(?:^|\/)[:$]([A-Za-z_][A-Za-z0-9_]*)/g)].map((match) => match[1]);
}

export function canonicalPath(path) {
  return path.replace(/(^|\/)\$([A-Za-z_][A-Za-z0-9_]*)/g, "$1:$2");
}

/** Match the route collision check used when importing another module. */
export function routeShape(path) {
  return canonicalPath(path).replace(/(^|\/):[A-Za-z_][A-Za-z0-9_]*/g, "$1:")
    .replace(/\/+$/, "").toLowerCase();
}

export function isRouteParam(kind, value) {
  return typeof value === "string" && value !== "." && value !== ".." &&
    Object.hasOwn(patterns, kind) && patterns[kind].test(value);
}

export function routeParam(kind, value) {
  if (!isRouteParam(kind, value)) throw new Error(`Expected a ${kind} route parameter`);
  return value;
}

/** Once declared, cover every name. A typo cannot silently opt a parameter out. */
export function checkRouteParams(path, params) {
  if (params === undefined) return;
  const names = paramNamesOf(path);
  if (!params || typeof params !== "object" || Array.isArray(params) ||
      new Set(names).size !== names.length || Object.keys(params).length !== names.length ||
      names.some((name) => !Object.hasOwn(params, name))) {
    throw new Error(`Route ${path} must declare params for exactly [${names.join(", ")}]`);
  }
  for (const name of names) {
    if (typeof params[name] !== "string" || !Object.hasOwn(patterns, params[name])) {
      throw new Error(`Route ${path} needs a kind for ${name} from ${Object.keys(patterns).join(", ")}`);
    }
  }
}

/** Without declared kinds every value is right, so a view for the others would never open. */
export function checkRecovery(path, params) {
  if (params === undefined) {
    throw new Error(`Route ${path} names an invalidParamsView, which opens for no address before the route declares its params`);
  }
}

/** Keep declarations per router. Duplicate routes must agree even across dialects. */
export function indexRouteParams(routes) {
  const index = new Map();
  const destinations = new Map();
  for (const { path, params, invalidParamsView } of routes) {
    checkRouteParams(path, params);
    if (invalidParamsView !== undefined) checkRecovery(path, params);
    const key = canonicalPath(path);
    // A URL doesn't carry the placeholder name. Two different keys for one
    // destination would make the generator promise a check the router can't select.
    const shape = routeShape(path);
    const previous = destinations.get(shape);
    if (previous !== undefined && previous !== key && (params || index.get(previous))) {
      throw new Error(`Conflicting parameter declarations for routes ${previous} and ${key}`);
    }
    destinations.set(shape, key);
    const existing = index.get(key);
    if (index.has(key) && paramNamesOf(path).some((name) => existing?.[name] !== params?.[name])) {
      throw new Error(`Conflicting parameter declarations for route ${key}`);
    }
    index.set(key, params && { ...params });
  }
  return index;
}
