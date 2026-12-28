**When one screen fails, the menu stays.** A screen that threw an error, or a part of it that could
not be loaded after a deploy, took the whole app away. Only an English line and a button that showed
the error's own text to everybody were left. Now only the screen is replaced. A page says that it could
not be shown and offers to reload, in the language of the app. Another menu entry leads on, and the same
one tries again; a part that could not be loaded needs the reload. A screen that throws the router's
`notFound()` keeps the menu too, and says that the item could not be found. The error still reaches the
console and `terp verify --profile full`, and only development shows its text. When the menu itself fails,
the same page is shown without it.
