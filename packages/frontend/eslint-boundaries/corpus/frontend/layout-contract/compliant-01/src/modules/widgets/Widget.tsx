import { HubCard, HubPage } from "@terpjs/react-core";
export function Widget() {
  return (
    <HubPage title={{ id: "widgets.title", message: "Notities" }}>
      <HubCard title={{ id: "widgets.all", message: "Alle notities" }} to="/notes" />
    </HubPage>
  );
}
