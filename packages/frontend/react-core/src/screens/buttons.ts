/**
 * The buttons and links of an app, tried by a person who has its lowest role: the second round of
 * `terp verify --only frontend-screens` (ADR 0272).
 *
 * The app opens once more, signed in as that person, and each button on a page of the app's own is
 * pressed. The server says what they may not do. Red are two things: a write that the guard of a
 * module refuses, and a page that this person may not open. What {@link Round} finds wrong with a
 * screen is not said here: the administrator's round has said it.
 */
import { asked, at, CALM, marked, MOST_STUCK, PROFILE, QUIET, Round, words, type Finding, type Given, type Route } from "./openScreens";
import { plain, wordsOf, type Call } from "./servedApi";
import { watched } from "./watch";

export interface GivenPerson extends Given {
  /** The name of the lowest role, which this person has. */
  person: string;
  /** The routes that nobody may open, as the first round found them. */
  closed: readonly string[];
  /** The routes of the app's own that did not open in the first round, which has said so. */
  unopened: readonly string[];
}

/** A screen of the app's own that this person can open. */
interface Page {
  address: string;
  route: Route;
}

/** The row of a list that a button or a link is in. */
interface Row {
  /** What the row says beside its buttons and links. */
  words: string[];
  /** Which of the rows on the page it is. */
  number: number;
}

/** A button or a link, as a finding names it. */
interface Named {
  label: string;
  row: Row | null;
  /** It is a choice in a menu, which is no element that something can stand around. */
  isChoice: boolean;
}

/** What pressing one button came to. */
interface Did extends Named {
  /** It sends what is filled in on the page. */
  isForm: boolean;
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

interface Leads extends Named {
  from: Page;
  route: Route;
  address: string;
}

/** How many buttons of one page are pressed. */
const MOST_BUTTONS = 40;
/** How many screens that did not open are named. */
const MOST_NAMED = 3;

const PAGE = marked("page");
/** What nobody sees now, and what leads round the app: the tabs and the trail above a page. A style sheet is not asked. */
const APART = [
  "nav", '[role="tablist"]', '[role="menu"]', "dialog:not([open])", "[hidden]", "[inert]", '[aria-hidden="true"]',
  '[style*="display: none"]', '[style*="visibility: hidden"]',
].join();
/** What the framework puts around a list to look at it in another way. It asks for the same rows. */
const VIEW = [marked("dataview-column-sort"), `${marked("dataview-pager")} *`, `${marked("dataview-toolbar-layout")} *`].join();
const DISABLED = ':disabled, [aria-disabled="true"]';
const DIALOG = 'dialog[open], [role="dialog"]:not(dialog), [role="alertdialog"]:not(dialog)';
const CHOICE = '[role="menu"] [role^="menuitem"]';
const ROW = 'tr, li, [role="row"]';

const all = (selector: string, within: ParentNode = document): HTMLElement[] => [...within.querySelectorAll<HTMLElement>(selector)];
const buttons = (): HTMLElement[] =>
  all(`${PAGE} button`).filter((one) => !one.closest(APART) && !one.matches(VIEW));
const nameOf = (one: Element): string => `"${one.getAttribute("aria-label") ?? words(one)}"`;
const asksForMore = (route: Route): boolean => (route.role ?? route.permission) !== undefined;
const isWrite = (call: Call): boolean => !["GET", "HEAD", "OPTIONS"].includes(call.method);

function rowOf(one: Element): Row | null {
  const row = one.closest(ROW);
  if (row === null) return null;
  const rest = row.cloneNode(true) as Element;
  for (const other of all("button, a[href]", rest)) other.replaceWith(" ");
  // The text of each cell on its own: nothing stands between two of them.
  const texts = document.createTreeWalker(rest, NodeFilter.SHOW_TEXT);
  const said: string[] = [];
  while (texts.nextNode()) said.push(...wordsOf(texts.currentNode.nodeValue!));
  return { words: said, number: all(ROW).indexOf(row as HTMLElement) };
}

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
  // The app says which role holds a right of the framework, so only the right is worth asking.
  const action = role === "admin" ? "admin" : permission?.startsWith("terp.") ? "read" : "write";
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
  /** What was told of a row, with its number: the next row has the same button. */
  private readonly toldOfRow = new Map<string, number>();
  /** The forms whose writes are refused, for what leads to them. */
  private readonly forms: { finding: Finding; page: Page; need: Need }[] = [];
  private openedAt = 0;
  /** What is heard now can still come from the last press. */
  private isAfterPress = false;
  /** The screens on which not every button was pressed, because the round was over. */
  private cutOff = 0;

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
    this.tellUnopened();
    for (const page of this.pages) if (!(await this.pressAll(page))) break;
    if (this.cutOff > 0) this.tellNote(`not every button on ${this.cutOff} screen(s) was pressed: ${this.whyOver()}`);
    const links = this.links.filter(({ route }) => asksForMore(route));
    for (const [number, link] of links.entries()) {
      if (this.isOver()) {
        this.tellNote(`${links.length - number} link(s) to a page that asks for a role or a permission were not followed: ${this.whyOver()}`);
        break;
      }
      await this.visit(link);
      if (watched.denied) this.tellClosed("link", link);
    }
    this.tellWhatLeads();
    found.done = true;
  }

  /**
   * Name the screens that did not open for this person, unless the first round has. A page that asks for
   * more than they have is no news, unless every page does.
   */
  private tellUnopened(): void {
    const { by, pages, routes } = this;
    const missed = routes.filter(({ own, state, path }) => own && state !== "opened" && !by.unopened.includes(path));
    const isCut = (route: Route): boolean => this.isOver() && route.state === "not tried";
    this.cutOff = missed.filter(isCut).length;
    const isNews = (route: Route): boolean => pages.length === 0 || (route.state !== "led on" && !by.found.closed?.includes(route.path));
    const names = missed.filter((route) => !isCut(route) && isNews(route)).map(({ name }) => name);
    if (names.length === 0) return;
    const more = names.length > MOST_NAMED ? `; and ${names.length - MOST_NAMED} more` : "";
    this.tellNote(`${names.length} screen(s) did not open for the role ${by.person}, so no button on them was pressed: ${names.slice(0, MOST_NAMED).join("; ")}${more}`);
  }

  private whyOver(): string {
    return this.stuck >= MOST_STUCK ? `${MOST_STUCK} screens did not come to rest` : "the time was over";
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
    if (!this.isAfterPress) for (const call of calls.filter(isWrite)) this.unprompted.add(asked(call));
    this.isAfterPress = false;
    super.clear();
  }

  private linksHere(from: Page): Leads[] {
    return all(`${PAGE} a[href]`).flatMap((link) => {
      const to = at(link.getAttribute("href")!);
      if (to === null || to.origin !== window.location.origin || link.closest(APART) || link.matches(`${DISABLED}, [download]`)) return [];
      const route = this.routeAt(to.pathname);
      if (route === undefined || route === from.route) return [];
      return [{ from, label: nameOf(link), row: rowOf(link), isChoice: false, route, address: to.pathname + to.search }];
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
      if (this.isOver()) {
        this.cutOff += 1;
        return true;
      }
      if (document.body.innerHTML !== shown) {
        if (!(await this.reopen(page))) {
          this.tellNote(`${page.route.name}: ${last === "" ? "its buttons were not pressed: it did not open again" : `its other buttons were not pressed: it did not open again after ${last}`}`);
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
    const row = rowOf(button);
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
      label: label.join(" and then "), isForm, isChoice: choice !== undefined, row, choices,
      refused: api.calls.filter((call) => call.guard !== null && isWrite(call)),
      left: this.pathname() === here ? null : this.pathname(),
      isSignedOut: api.calls.some((call) => call.status === 401),
      after: performance.now() - this.openedAt,
    };
    if (did.left !== null && watched.denied) did.closed = this.routeAt(did.left);
    api.calls = [];
    this.isAfterPress = true;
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
    const { label, row, isChoice } = did;
    if (leads !== undefined) this.led.push({ from: page, label, row, isChoice, route: leads, address: did.left! });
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
      this.tellClosed("button", { from: page, label, row, isChoice, route: did.closed, address: did.left! });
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

  private tellRefused(page: Page, did: Did, call: Call): void {
    const [kind, name] = call.guard!.needs.split(":");
    const needs = need(call.guard!.module, kind === "role" ? name : undefined, kind === "permission" ? name : undefined);
    const why = needs.words === "" ? `which the role ${this.by.person} may not do` : `which needs ${needs.words}`;
    const finding = this.sayOnce(`the button ${did.label} sends ${inShort(call)}, ${why}`, page, did, `sends ${asked(call)}`, needs);
    if (finding === null) return;
    if (call.line !== null && !finding.lines.includes(call.line)) finding.lines.push(call.line);
    if (did.isForm && needs.onRoute !== "") this.forms.push({ finding, page, need: needs });
  }

  private tellClosed(kind: "button" | "link", leads: Leads): void {
    const { from, label, route } = leads;
    if (this.by.closed.includes(route.path)) return;
    const needs = need(route.own ? route.module : "", route.role, route.permission);
    this.sayOnce(`the ${kind} ${label} leads to ${route.path}, which needs ${needs.words}`, from, leads, `leads to ${route.path}`, needs);
  }

  /** The name of a button in *row* without what changes from row to row: "Remove" for "Remove Big order". */
  private kindOf(label: string, row: Row): string {
    return wordsOf(label).filter((word) => !/\d/.test(word) && !row.words.includes(word) && !this.given.api.toldWord(word)).join(" ");
  }

  /** The finding *what*, now also on *page*. The other rows of a list have the same button, so what it *does* there is told once. */
  private sayOnce(what: string, page: Page, one: Named, does: string, needs: Need): Finding | null {
    const { row, label, isChoice } = one;
    const inRow = row === null ? "" : `${this.kindOf(label, row)} ${does} on ${page.route.name}`;
    let finding = this.told.get(what);
    if (finding === undefined) {
      if (row !== null && (this.toldOfRow.get(inRow) ?? row.number) !== row.number) return null;
      const repair = isChoice ? `leave it out of the menu without ${needs.asks}` : `put ${needs.around} around it`;
      finding = { what, on: [], lines: [], repair: [`${repair}${needs.action}`] };
      this.told.set(what, finding);
      this.given.found.red.push(finding);
    }
    if (row !== null && !this.toldOfRow.has(inRow)) this.toldOfRow.set(inRow, row.number);
    if (!finding.on.includes(page.route.name)) finding.on.push(page.route.name);
    return finding;
  }

  /** Where a whole screen is a form, its route can ask for the role. Then what leads there must ask too. */
  private tellWhatLeads(): void {
    for (const { finding, page: { route }, need: needs } of this.forms) {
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
