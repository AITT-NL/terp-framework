import { defineModuleManifest } from "@terpjs/contract";
import { Book } from "./Book";

// The kind of a route's parameter is no copy, also where the parameter is named like a
// component's text property.
export const manifest = defineModuleManifest({
  name: "books",
  routes: [
    { path: "/books/:label/:title", view: "Book", params: { label: "slug", title: "string" } },
  ],
});

export const views = { Book };
