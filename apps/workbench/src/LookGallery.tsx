import { useState } from "react";
import { AppearanceProvider, Button, Checkbox, Select, TerpMark, type Theme } from "@terpjs/react-core";
import { looks } from "@terpjs/contract/looks";
import styles from "./LookGallery.module.css";

export const screens = [
  { value: "login-page", label: "Sign in" },
  { value: "hub-page", label: "Home" },
  { value: "overview-page", label: "Overview" },
  { value: "attention-page", label: "Attention" },
  { value: "directory-page", label: "Directory" },
  { value: "detail-page", label: "Detail" },
  { value: "form-page", label: "Form" },
];

// Same fixture, viewport and palette for each preset. Keep real controls
// out of the tab order until the user chooses the preview to open.
export function LookGallery({ screen, theme, select }: {
  screen: string;
  theme: Theme;
  select: (look: string, screen: string) => void;
}) {
  const [task, setTask] = useState(screen);
  // A development frame can load hundreds of modules. Let the first two
  // examples paint before requesting the rest. All choices work immediately.
  const [loaded, setLoaded] = useState("");
  const batch = task + "-" + theme;
  const [phone, setPhone] = useState(false);
  const [gray, setGray] = useState(false);
  return (
    <section aria-label="Compare starting looks" className={styles.gallery}>
      <div className={styles.filters}>
        <label>Screen
          <Select<string> options={screens} value={task} onValueChange={setTask} />
        </label>
        <Checkbox label="Phone" checked={phone} onChange={setPhone} />
        <Checkbox label="Grayscale" checked={gray} onChange={setGray} />
      </div>
      <div className={phone ? styles.phones : styles.desktops}>
        {Object.entries(looks).map(([key, look], index) => (
          <div className={styles.tile} key={key}>
            <div className={styles.viewport} aria-hidden="true" inert>
              {(index < 2 || loaded === batch) && (
                <iframe key={batch} className={gray ? styles.gray : styles.frame} title={look.name + " sample"}
                  onLoad={index < 2 ? () => setLoaded(batch) : undefined}
                  tabIndex={-1} width={phone ? 390 : 1280} height={phone ? 844 : 820}
                  src={location.pathname + "?" + new URLSearchParams({ frame: "gallery", review: task, look: key, theme })} />
              )}
            </div>
            <AppearanceProvider appearance={look.appearance}>
              <Button variant="ghost" fullWidth aria-label={"Open " + look.name} onClick={() => select(key, task)}>
                <span className={styles.mark}><TerpMark /></span>
                {look.name}
              </Button>
            </AppearanceProvider>
          </div>
        ))}
      </div>
    </section>
  );
}
