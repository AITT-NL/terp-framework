**Apps can choose their own marks, icons, buttons, navigation and screen layouts.**
Compare eight starting points in the [workbench](apps/workbench/README.md#compare-reference-looks).
Try the mobile menus and export a combination. Run `npx terp-look atlas --overview`
to see the options for `renderTerpApp` and the screen. Use `cardPreview` on a
DataView list or `groupCardsBy` on a grid. Users retain the table and card switch.

The default mark and new template favicon now use a transparent fold. Existing
apps keep their assets. New apps use the tab icon separately from the in-app
mark. Choose top or bottom links for short mobile navigation. On a phone,
status groups retain their counts and previews expand below a record.
ResourceList and StatGroup follow the selected composition. Use `npx terp-look atlas --mark` for a replacement SVG.
Narrow breadcrumbs use a muted back link with a chevron. Record titles lose the
underline and selected tabs and module links use a dot. Keyboard focus stays visible.

Choose a sign-in design, a home layout and list markers separately. Generated
modules give ResourceList a visible name for optional initials. The workbench
previews sign-in without accepting credentials.

Choose `appearance.formLayout` and `appearance.detailLayout` independently.
Add a decorative `icon` to a Field or `titleIcon` to a Card. A DetailPage
with two or three direct Cards can take `columns={overview.detail}` from
the export. The editor keeps unfinished sample fields when you switch
between desktop and phone. Previous and next links stay clear of a fixed
bottom menu.
