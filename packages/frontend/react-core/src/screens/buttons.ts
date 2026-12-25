/**
 * The buttons and links of an app, tried by a person who has its lowest role: the second round of
 * `terp verify --only frontend-screens` (ADR 0272).
 *
 * The app opens once more, signed in as that person, and each button on a page of the app's own is
 * pressed. The server says what they may not do. Red are two things: a write that the guard of a
 * module refuses, and a page that this person may not open. What {@link Round} finds wrong with a
 * screen is not said here: the administrator's round has said it.
 */
import { asked, at, CALM, marked, PROFILE, QUIET, Round, words, type Finding, type Given, type Route } from "./openScreens";
import { plain, type Call } from "./servedApi";
import { watched } from "./watch";

export interface GivenPerson extends Given {
  /** The name of the lowest role, which this person has. */
  person: string;
  /** The routes that nobody may open, as the first round found them. */
  closed: readonly string[];
}

/** A screen of the app's own that this person can open. */
interface Page {
  address: string;
  route: Route;
}

/** What pressing one button came to. */
interface Did {
  label: string;
  /** It sends what is filled in on the page. */
  isForm: boolean;
  /** It is a choice in a menu, which is no element that something can stand around. */
  isChoice: boolean;
  isInRow: boolean;
  /** The writes that the guard of a module refused. */
  refused: Call[];
  /** Where it led to, and the route there where this person may not open it. */
  left: string | null;
  closed?: Route;
  /** How many choices are in the menu that it opened. */
  choices: number;
  /** The app knows its person no more. */
  isSignedOut: boolean;
  /** Milliseconds since the page was opened. */
  after: number;
}

interface Leads {
  from: Page;
  label: string;
  isInRow: boolean;
  isChoice?: boolean;
  route: Route;
  address: string;
}

/** How many buttons of one page are pressed. */
const MOST_BUTTONS = 40;

const PAGE = marked("page");
/** What nobody sees now, and what leads round the app: the tabs and the trail above a page. */
const APART = 'nav, [role="tablist"], [role="menu"], dialog:not([open]), [hidden], [inert], [aria-hidden="true"]';
/** What the framework puts around a list to look at it in another way. It asks for the same rows. */
const VIEW = [marked("dataview-column-sort"), `${marked("dataview-pager")} *`, `${marked("dataview-toolbar-layout")} *`].join();
const DISABLED = ':disabled, [aria-disabled="true"]';
const DIALOG = 'dialog[open], [role="dialog"]:not(dialog), [role="alertdialog"]:not(dialog)';
const CHOICE = '[role="menu"] [role^="menuitem"]';
const ROW = 'tr, li, [role="row"]';

const all = (selector: string, within: ParentNode = document): HTMLElement[] => [...within.querySelectorAll<HTMLElement>(selector)];
const buttons = (): HTMLElement[] =>
  all(`${PAGE} button`).filter((one) => !one.closest(APART) && !one.matches(`[role="tab"], ${VIEW}`));
const nameOf = (one: Element): string => `"${one.getAttribute("aria-label") ?? words(one)}"`;
const isWrite = (call: Call): boolean => !["GET", "HEAD", "OPTIONS"].includes(call.method);

/** What a guard or a route asks for, in words, and as the lines of code that ask the same. */
interface Need {
  words: string;
  /** Around a button or a link. */
  around: string;
  /** Which action it is, for a role of the app's own: the app says which roles an action asks for. */
  action: string;
  /** What a choice in a menu asks. */
  asks: string;
  /** On a route, and on an entry of the menu. */
  onRoute: string;
}

function need(module: string, role?: string, permission?: string): Need {
  const told = [role && `the role ${role}`, permission && `the permission ${permission}`].filter(Boolean).join(" and ");
  const action = role === "admin" ? "admin" : "write";
  const props = [
    `action="${action}"`, module && `module="${module}"`, permission && `permission="${permission}"`,
  ];
  return {
    words: told,
    around: `<Authorized ${props.filter(Boolean).join(" ")}>`,
    action: [undefined, "editor", "admin"].includes(role) ? "" : `, or action="admin": the one that ${role} is enough for`,
    asks: [`useCan("${action}"${module && `, "${module}"`})`, permission && `useHasPermission("${permission}")`].filter(Boolean).join(" && "),
    onRoute: [role && `role: "${role}"`, permission && `permission: "${permission}"`].filter(Boolean).join(", "),
  };
}

/** A plain value that *field* takes: the browser holds back a form with an empty required field. */
function example(field: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement): string {
  if (field instanceof HTMLSelectElement) return [...field.options].find((one) => one.value !== "" && !one.disabled)?.value ?? "";
  const today = new Date().toISOString();
  const values: Record<string, string> = {
    date: today.slice(0, 10), "datetime-local": today.slice(0, 16), month: today.slice(0, 7), time: "10:00", week: `${today.slice(0, 4)}-W20`,
    number: "1", email: "someone@example.com", url: "https://example.com", tel: "0201234567", file: "",
  };
  const least = "min" in field ? field.min : "";
  if (["number", "date", "datetime-local", "month"].includes(field.type) && least !== "") {
    return field.type === "number" || least > values[field.type]! ? least : values[field.type]!;
  }
  const plainText = ["numeric", "decimal"].includes(field.inputMode) ? "1" : "Example 1";
  const text = values[field.type] ?? plainText.padEnd(field.minLength, "1");
  return field.maxLength > 0 ? text.slice(0, field.maxLength) : text;
}

/** Fill in what is still empty in *fields*, as somebody who types does. */
function fillIn(fields: Iterable<Element>): void {
  for (const field of fields) {
    if (!field.matches("input, select, textarea") || field.matches(`${DISABLED}, [readonly]`)) continue;
    const input = field as HTMLInputElement;
    if (["checkbox", "radio"].includes(input.type)) {
      if (input.required && !input.validity.valid) input.click();
      continue;
    }
    const value = input.value === "" ? example(input) : "";
    if (value === "") continue;
    // React hears of a value only where it was set past its own setter.
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")!.set!.call(input, value);
    for (const name of ["input", "change", "focusout"]) input.dispatchEvent(new Event(name, { bubbles: true }));
  }
}

class Buttons extends Round {
  private readonly pages: Page[] = [];
  private readonly links: Leads[] = [];
  private readonly led: Leads[] = [];
  /** The writes that a screen sends by itself, without a press. */
  private readonly unprompted = new Set<string>();
  private readonly told = new Map<string, Finding>();
  /** What was told of a row: the next row has the same button. */
  private readonly toldOfRow = new Set<string>();
  /** The forms whose writes are refused, for what leads to them. */
  private readonly forms: { finding: Finding; page: Page; need: Need }[] = [];
  private openedAt = 0;

  constructor(private readonly by: GivenPerson) {
    super(by);
    by.api.staysSignedIn = true;
  }

  // ------------------------------------------------------------------ what the first round says

  protected override say(): void {}
  protected override note(): void {}

  // ------------------------------------------------------------------ the round

  override async run(): Promise<void> {
    const { found, person } = this.by;
    found.pressed = 0;
    // Whoever is asked by the browser itself says yes, and nothing opens or prints.
    Object.assign(globalThis, { confirm: () => true, prompt: () => "Example 1", alert: () => {}, print: () => {}, open: () => null });
    await super.run();
    found.done = false;
    if (this.routes.length === 0) this.tellNote(`no button was pressed: the app did not open for the role ${person}`);
    for (const [number, page] of this.pages.entries()) {
      if (this.isOver()) {
        this.tellNote(`the buttons on ${this.pages.length - number} screen(s) were not pressed: ${this.stuck > 0 ? "too many screens did not come to rest" : "the time was over"}`);
        break;
      }
      if (!(await this.pressAll(page))) break;
    }
    for (const link of this.links) if (await this.isClosed(link)) this.tellClosed("link", link);
    this.tellWhatLeads();
    found.done = true;
  }

  protected override async look(address: string, name: string, why: string | null, route: Route): Promise<boolean> {
    const links = this.linksHere({ address, route });
    const opened = await super.look(address, name, why, route);
    if (opened && route.own && !this.pages.some((page) => page.address === address)) {
      this.pages.push({ address, route });
      this.links.push(...links);
    }
    return opened;
  }

  protected override clear(): void {
    const { calls } = this.given.api;
    for (const call of calls.filter(isWrite)) this.unprompted.add(asked(call));
    super.clear();
  }

  private linksHere(from: Page): Leads[] {
    return all(`${PAGE} a[href]`).flatMap((link) => {
      const to = at(link.getAttribute("href")!);
      if (to === null || to.origin !== window.location.origin || link.closest(APART) || link.hasAttribute("download")) return [];
      const route = this.routeAt(to.pathname);
      if (route === undefined || route === from.route) return [];
      return [{ from, label: nameOf(link), isInRow: link.closest(ROW) !== null, route, address: to.pathname + to.search }];
    });
  }

  // ------------------------------------------------------------------ one screen

  /** Press each button on *page*. Whether the next page can be tried. */
  private async pressAll(page: Page): Promise<boolean> {
    const { found, person } = this.by;
    let shown = "";
    let last = "";
    let pressed = 0;
    let count = 0;
    // A choice of a menu is one more thing to press: the button that opens the menu, and then the choice.
    const steps: [number, number?][] = [];
    for (let number = 0; ; ) {
      if (this.isOver()) return true;
      if (document.body.innerHTML !== shown) {
        if (!(await this.reopen(page))) {
          if (last !== "") this.tellNote(`${page.route.name}: its other buttons were not pressed: it did not open again after ${last}`);
          return true;
        }
        shown = document.body.innerHTML;
        // A press can put a button away for good, and then the next one has its place.
        number = Math.max(0, number - Math.max(0, count - buttons().length));
        count = buttons().length;
      }
      const step = steps.shift() ?? (number < buttons().length ? [number++] as [number, number?] : null);
      if (step === null) return true;
      if (pressed === MOST_BUTTONS) {
        this.tellNote(`${page.route.name}: ${MOST_BUTTONS} of its buttons were pressed, and it has more`);
        return true;
      }
      const did = await this.press(...step);
      if (did === null) continue;
      pressed += 1;
      found.pressed! += 1;
      last = did.label;
      for (let choice = 0; choice < did.choices; choice += 1) steps.push([step[0], choice]);
      if (did.isSignedOut) {
        this.tellNote(`no other button was pressed: after ${did.label} on ${page.route.name} the app does not know its person any more`);
        return false;
      }
      await this.weigh(page, step, did);
    }
  }

  /** Open *page* anew, so that nothing is left of the last press. */
  private async reopen(page: Page): Promise<boolean> {
    const why = await this.visit(page);
    const isOpen = why === null && !watched.denied && watched.thrown.length === 0 && this.shownError() === null;
    return isOpen && this.routeAt(this.pathname()) === page.route;
  }

  /** Go to *address* from another screen: the router would keep the one that is open. */
  private async visit({ address, route }: Page): Promise<string | null> {
    this.push(route.path === PROFILE ? "/" : PROFILE);
    await this.settle();
    this.clear();
    this.openedAt = performance.now();
    this.push(address);
    return this.rest();
  }

  /**
   * Press the button that is *number* on the page, and then *choice* of the menu it opens. A form is
   * filled in first, and a dialog that opens is answered.
   */
  private async press(number: number, choice?: number): Promise<Did | null> {
    const isForm = await this.fillFor(number);
    const button = buttons()[number];
    if (button === undefined || button.matches(DISABLED)) return null;
    this.clear();
    const { api } = this.given;
    const here = this.pathname();
    const before = new Set(all(`${DIALOG}, ${CHOICE}`));
    const news = (selector: string): HTMLElement[] => all(selector).filter((one) => !before.has(one));
    const names = [nameOf(button)];
    const hasActed = (): boolean => api.calls.some(isWrite) || this.pathname() !== here;
    const click = async (one: HTMLElement): Promise<void> => {
      one.click();
      await this.settle();
    };
    const start = async (): Promise<boolean> => {
      await click(button);
      if (choice === undefined) return true;
      const chosen = news(CHOICE)[choice];
      if (chosen === undefined || chosen.matches(DISABLED)) return false;
      names[1] = nameOf(chosen);
      await click(chosen);
      return true;
    };
    const isPressed = await start();
    const choices = choice === undefined ? news(CHOICE).length : 0;
    const label = [...names];
    // Of the last two buttons of a dialog one says yes. The other one closes it, and then it is opened again.
    for (const back of [1, 2]) {
      if (!isPressed || hasActed()) break;
      if (back === 2 && label.length > names.length && news(DIALOG).length === 0) await start();
      const dialog = news(DIALOG).at(-1);
      if (dialog === undefined) break;
      fillIn(all("input, select, textarea", dialog));
      await this.settle();
      const answer = all("button", dialog).filter((one) => !one.matches(DISABLED)).at(-back);
      if (answer === undefined) break;
      label.splice(names.length, 1, nameOf(answer));
      await click(answer);
    }
    const did: Did = {
      label: label.join(" and then "), isForm, isChoice: choice !== undefined, isInRow: button.closest(ROW) !== null, choices,
      refused: api.calls.filter((call) => call.guard !== null && isWrite(call)),
      left: this.pathname() === here ? null : this.pathname(),
      isSignedOut: api.calls.some((call) => call.status === 401),
      after: performance.now() - this.openedAt,
    };
    if (did.left !== null && watched.denied) did.closed = this.routeAt(did.left);
    api.calls = [];
    return isPressed ? did : null;
  }

  /** Fill in what the button that is *number* sends: its form, or the page where it waits for that. */
  private async fillFor(number: number): Promise<boolean> {
    const button = buttons()[number] as HTMLButtonElement | undefined;
    const isWaiting = button?.form === null && button.matches(DISABLED);
    const fields = isWaiting ? all("input, select, textarea", button.closest(PAGE)!) : [...(button?.form?.elements ?? [])];
    if (fields.length === 0) return false;
    fillIn(fields);
    await this.settle();
    return true;
  }

  /** Wait until nothing goes on any more. What a screen still misses then is not asked here. */
  private async settle(): Promise<void> {
    const { api, moves, answerMs, importsSettled } = this.given;
    const start = performance.now();
    let [seen, quiet, calm] = [-1, 0, 0];
    while (quiet < QUIET && calm < CALM) {
      await importsSettled();
      await new Promise((turn) => setTimeout(turn, 0));
      const open = api.open.filter((call) => !this.lasting.has(asked(call)));
      if (performance.now() - start > answerMs) {
        for (const call of open) this.lasting.add(asked(call));
        return;
      }
      const isBusy = open.length > 0 || watched.router?.state.status === "pending";
      quiet = moves.count === seen && !isBusy ? quiet + 1 : 0;
      calm = isBusy ? 0 : calm + 1;
      seen = moves.count;
    }
  }

  // ------------------------------------------------------------------ the judgement

  /**
   * Tell what *did* came to, once it was sure. Something else can happen in the moment of a press: the
   * page says that somebody is there, or saves a draft. So the page is opened again and left alone for
   * as long as it was open, and then the button is pressed once more.
   */
  private async weigh(page: Page, step: [number, number?], did: Did): Promise<void> {
    const leads = did.left === null ? undefined : this.routeAt(did.left);
    if (leads !== undefined) this.led.push({ from: page, label: did.label, isInRow: did.isInRow, isChoice: did.isChoice, route: leads, address: did.left! });
    const isNew = (call: Call): boolean => !this.unprompted.has(asked(call));
    if (!did.refused.some(isNew) && did.closed === undefined) return;
    // The next screen may send something by itself too.
    if (leads !== undefined) await this.visit({ address: did.left!, route: leads });
    const again = (await this.reopen(page)) ? await this.pressAlone(step, did.after) : null;
    const { person } = this.by;
    for (const call of did.refused.filter(isNew)) {
      if (again?.refused.some((other) => asked(other) === asked(call))) this.tellRefused(page, did, call);
      else this.tellNote(`${page.route.name}: ${did.label} sent ${inShort(call)}, which the role ${person} may not do, and it did not when it was pressed again: not judged`);
    }
    if (did.closed === undefined) return;
    if (again?.closed === did.closed) {
      this.tellClosed("button", { from: page, label: did.label, isInRow: did.isInRow, isChoice: did.isChoice, route: did.closed, address: did.left! });
    } else {
      this.tellNote(`${page.route.name}: ${did.label} led to ${did.closed.path}, which the role ${person} may not open, and it did not when it was pressed again: not judged`);
    }
  }

  private async pressAlone(step: [number, number?], after: number): Promise<Did | null> {
    await this.fillFor(step[0]);
    const until = performance.now() + Math.min(after, this.given.answerMs);
    while (performance.now() < until) await new Promise((turn) => setTimeout(turn, 0));
    await this.settle();
    return this.press(...step);
  }

  /** Whether this person may not open what *link* leads to, while somebody else may. */
  private async isClosed(link: Leads): Promise<boolean> {
    if ((link.route.role ?? link.route.permission) === undefined || this.isOver()) return false;
    await this.visit(link);
    return watched.denied;
  }

  private tellRefused(page: Page, did: Did, call: Call): void {
    const [kind, name] = call.guard!.needs.split(":");
    const needs = need(call.guard!.module, kind === "role" ? name : undefined, kind === "permission" ? name : undefined);
    const why = needs.words === "" ? `which the role ${this.by.person} may not do` : `which needs ${needs.words}`;
    const finding = this.sayOnce(`the button ${did.label} sends ${inShort(call)}, ${why}`, page, did.isInRow ? `sends ${asked(call)}` : null, needs, did.isChoice);
    if (finding === null) return;
    if (call.line !== null && !finding.lines.includes(call.line)) finding.lines.push(call.line);
    if (did.isForm && needs.onRoute !== "") this.forms.push({ finding, page, need: needs });
  }

  private tellClosed(kind: "button" | "link", { from, label, isInRow, isChoice, route }: Leads): void {
    if (this.by.closed.includes(route.path)) return;
    const needs = need(route.own ? route.module : "", route.role, route.permission);
    this.sayOnce(`the ${kind} ${label} leads to ${route.path}, which needs ${needs.words}`, from, isInRow ? `leads to ${route.path}` : null, needs, isChoice);
  }

  /** The finding *what*, now also on *page*. Each row of a list has the same buttons, so *ofRow* is told once. */
  private sayOnce(what: string, page: Page, ofRow: string | null, needs: Need, isChoice = false): Finding | null {
    const row = `${ofRow} on ${page.route.name}`;
    let finding = this.told.get(what);
    if (finding === undefined) {
      if (ofRow !== null && this.toldOfRow.has(row)) return null;
      const repair = isChoice ? `leave it out of the menu without ${needs.asks}` : `put ${needs.around} around it`;
      finding = { what, on: [], lines: [], repair: [`${repair}${needs.action}`] };
      this.told.set(what, finding);
      this.given.found.red.push(finding);
    }
    if (ofRow !== null) this.toldOfRow.add(row);
    if (!finding.on.includes(page.route.name)) finding.on.push(page.route.name);
    return finding;
  }

  /** Where a whole screen is a form, its route can ask for the role. Then what leads there must ask too. */
  private tellWhatLeads(): void {
    for (const { finding, page: { route }, need: needs } of this.forms) {
      if (route.role !== undefined || route.permission !== undefined) continue;
      const from = [...this.links, ...this.led].filter((one) => one.route === route);
      const places = [...new Set(from.map(({ label, from }) => `${label} on ${from.route.name}`))];
      const entries = watched.manifests.flatMap(({ nav }) => nav ?? []).filter((entry) => (
        this.routeAt(entry.to) === route && entry.role === undefined && entry.permission === undefined
      ));
      const menu = entries.map(({ label }) => `"${typeof label === "string" ? label : "message" in label ? label.message : label.framework}"`);
      const line = `or, if ${route.path} is only for that, put ${needs.onRoute} on its route in module.tsx`
        + (menu.length > 0 ? ` and on ${menu.join(" and ")} in the menu` : "")
        + (places.length > 0 ? `, and ${needs.around} around what leads there: ${places.join("; ")}` : "");
      if (!finding.repair!.includes(line)) finding.repair!.push(line);
    }
  }

  private tellNote(text: string): void {
    this.given.found.notes.push(text);
  }
}

const inShort = (call: Call): string => `${call.method} ${plain(call.address).split("?")[0]}`;

/** Open the app as *given.person*, press the buttons on its pages, and fill `given.found`. */
export function pressButtons(given: GivenPerson): Promise<void> {
  return new Buttons(given).run();
}
