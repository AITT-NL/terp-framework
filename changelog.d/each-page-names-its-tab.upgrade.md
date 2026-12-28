**The framework sets `document.title` now.** An app that did so itself can remove that code: the title
of the page is enough. Where it stays, it wins when it runs in an effect of the screen after the page
has its title, and the framework writes again when the title of the page changes or the page goes away.
The `<title>` in `frontend/index.html` is still what the tab says until the first page is shown. A
browser test that expects the focus on the menu after a choice there, or on nothing after a button that
opens another page, now finds it on the heading. A test that looks for "Not Found" at an address that no
route has finds "This item could not be found.". The heading of a page that failed, and of an address that
does not exist or has a wrong value, is "Something went wrong" without the full stop. An `errorTitle` of
your own loses a full stop at its end there too, and keeps it in a message.
