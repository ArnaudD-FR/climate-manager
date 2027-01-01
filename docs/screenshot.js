"use strict";

const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");
const { URL } = require("url");
const mdi = require("@mdi/js");

// MDI icon paths of every "mdi:<name>" the panel source names, for the
// ha-icon stub (only these are shipped to the page).
const PANEL_SRC = path.resolve(__dirname, "../frontend/src");
const MDI_KEYS = [
  ...new Set(
    fs
      .readdirSync(PANEL_SRC, { recursive: true })
      .filter((f) => f.endsWith(".ts"))
      .flatMap((f) =>
        [
          ...fs
            .readFileSync(path.join(PANEL_SRC, f), "utf8")
            .matchAll(/mdi:([a-z0-9-]+)/g),
        ].map(([, name]) =>
          name.replace(/(^|-)([a-z0-9])/g, (_, __, c) => c.toUpperCase()),
        ),
      ),
  ),
].map((name) => "mdi" + name);
const mdiPaths = Object.fromEntries(MDI_KEYS.map((k) => [k, mdi[k]]));

const PROJECT_ROOT = path.resolve(__dirname, "..");
// THEME=light (default) or dark: HA theme of the harness; the captures go
// into <output>/<theme>/, with the same file names in both.
const THEME = process.env.THEME === "dark" ? "dark" : "light";
const SCREENSHOTS_DIR = path.join(
  process.env.OUTPUT_DIR
    ? path.resolve(process.env.OUTPUT_DIR)
    : path.join(__dirname, "screenshots"),
  THEME,
);
const PORT = 7654;

// ---------------------------------------------------------------------------
// Minimal static file server (serves project root)
// ---------------------------------------------------------------------------
const server = http.createServer((req, res) => {
  let pathname;
  try {
    pathname = new URL(req.url, `http://localhost:${PORT}`).pathname;
  } catch {
    res.writeHead(400);
    res.end();
    return;
  }

  if (pathname === "/" || pathname === "") pathname = "/docs/test-harness.html";

  const filePath = path.resolve(PROJECT_ROOT, pathname.replace(/^\//, ""));
  const normalized = filePath + (filePath.endsWith(path.sep) ? "" : "");
  if (!normalized.startsWith(PROJECT_ROOT)) {
    res.writeHead(403);
    res.end("Forbidden");
    return;
  }
  if (!fs.existsSync(filePath)) {
    res.writeHead(404);
    res.end("Not found");
    console.warn("  404", pathname);
    return;
  }

  const ext = path.extname(filePath);
  const mime = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css",
  };
  res.writeHead(200, {
    "Content-Type": mime[ext] || "text/plain",
    "Cache-Control": "no-store",
  });
  fs.createReadStream(filePath).pipe(res);
});

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------
async function main() {
  fs.mkdirSync(SCREENSHOTS_DIR, { recursive: true });

  await new Promise((resolve) => server.listen(PORT, "127.0.0.1", resolve));
  console.log(`Serving on http://localhost:${PORT}`);

  const browser = await chromium.launch({
    args: ["--no-sandbox", "--disable-setuid-sandbox"],
  });

  // Scenario mode: when a generated scenario.json is provided, pin the browser
  // clock + timezone to the scenario's moment so the panel's live computations
  // (zone active period, even/odd week parity, calendar "now") match the
  // coordinator-computed status in the same file. UTC throughout — schedule
  // "HH:MM" values are authored and evaluated in UTC.
  // Standard mode: a Monday 07:30, inside the Normal morning period that the
  // harness reports, so that the captures do not depend on when they are made.
  let pinnedTime = new Date("2026-06-01T07:30:00Z");
  const contextOptions = { timezoneId: "UTC" };
  if (process.env.SCENARIO_JSON) {
    const scenario = JSON.parse(
      fs.readFileSync(process.env.SCENARIO_JSON, "utf8"),
    );
    pinnedTime = new Date(scenario.now);
  }

  const context = await browser.newContext(contextOptions);
  const page = await context.newPage();
  await page.clock.install({ time: pinnedTime });
  await page.clock.pauseAt(pinnedTime);
  await page.setViewportSize({ width: 1280, height: 900 });

  // Capture browser-side logs and errors for debugging
  page.on("console", (msg) => {
    if (msg.type() === "error") console.error("  [browser error]", msg.text());
    else console.log("  [browser]", msg.text());
  });
  page.on("pageerror", (err) => console.error("  [page error]", err.message));

  // Inject MDI path data before any page script runs
  await page.addInitScript(`window.__MDI__ = ${JSON.stringify(mdiPaths)};`);

  // ------------------------------------------------------------------
  // Load harness and wait for panel to be ready
  // ------------------------------------------------------------------
  const HARNESS_PATH = process.env.HARNESS_PATH || "/docs/test-harness.html";
  const sep = HARNESS_PATH.includes("?") ? "&" : "?";
  console.log(`Loading harness (${THEME} theme)…`);
  await page.goto(
    `http://localhost:${PORT}${HARNESS_PATH}${sep}theme=${THEME}`,
  );

  // Wait for the tab-bar (means config loaded and panel rendered)
  await page.waitForFunction(
    () => {
      const el = document.querySelector("#mount climate-manager-panel");
      return el?.shadowRoot?.querySelector(".tab-bar") != null;
    },
    undefined,
    { timeout: 20000 },
  );

  await page.waitForTimeout(800); // let Lit settle
  console.log("Panel ready.");

  // ------------------------------------------------------------------
  // Helper: click a tab by its label text
  // ------------------------------------------------------------------
  async function clickTab(label) {
    const found = await page.evaluate((text) => {
      const host = document.querySelector("#mount climate-manager-panel");
      const btns = [
        ...(host?.shadowRoot?.querySelectorAll(".tab-bar ha-tab-group-tab") ??
          []),
      ];
      const btn = btns.find((b) => b.textContent.trim() === text);
      if (!btn) return false;
      btn.click();
      return true;
    }, label);
    if (!found) throw new Error(`Tab "${label}" not found`);
    await page.waitForTimeout(700);
  }

  // ------------------------------------------------------------------
  // Helper: click first card header inside a tab component (3-level shadow DOM)
  // rooms-tab   → climate-manager-room-card   → .card-header-row
  // persons-tab → climate-manager-person-card → .card-header-row
  // ------------------------------------------------------------------
  // roomId opens that room's card instead of the first one.
  async function expandFirstCard(componentTag, roomId = null) {
    const args = { tag: componentTag, roomId };
    await page.evaluate(({ tag, roomId }) => {
      const host = document.querySelector("#mount climate-manager-panel");
      const tab = host?.shadowRoot?.querySelector(tag);
      if (!tab) {
        console.warn("[screenshot] tab not found:", tag);
        return;
      }
      const isRooms = tag.includes("rooms");
      const cardTag = isRooms
        ? "climate-manager-room-card"
        : "climate-manager-person-card";
      const cards = [...(tab.shadowRoot?.querySelectorAll(cardTag) ?? [])];
      const card = roomId ? cards.find((c) => c.roomId === roomId) : cards[0];
      if (!card) {
        console.warn("[screenshot] card not found:", cardTag);
        return;
      }
      const header = card.shadowRoot?.querySelector(".card-header-row");
      if (!header) {
        console.warn("[screenshot] .card-header-row not found in", cardTag);
        return;
      }
      header.click();
    }, args);
    await page.waitForTimeout(900);
  }

  // Capture the whole page: the viewport grows to its height, so that no
  // room, person or assigned room is cut off.
  async function capturePage(file) {
    const height = await page.evaluate(
      () => document.documentElement.scrollHeight,
    );
    await page.setViewportSize({ width: 1280, height });
    await page.waitForTimeout(700);
    await page.screenshot({ path: file });
    await page.setViewportSize({ width: 1280, height: 900 });
  }

  // ------------------------------------------------------------------
  // Screenshots
  // ------------------------------------------------------------------
  const out = (p) => path.join(SCREENSHOTS_DIR, p);

  if (process.env.HARNESS_PATH) {
    // Scenario mode. Two kinds of capture:
    //   • Result screenshots (Overview + Rooms) — these show *what happens* at
    //     the variant's moment / world state (e.g. a person present vs. away),
    //     so they are captured per variant and suffixed with VARIANT_ID.
    //   • Configuration screenshots (Persons + per-zone schedules) — these show
    //     the static setup and are captured once (on the CAPTURE_CONFIG run).
    // Legacy single-moment scenarios set neither env var and keep the old
    // unsuffixed filenames.
    const variantId = process.env.VARIANT_ID || "";
    const captureConfig = !variantId || process.env.CAPTURE_CONFIG === "1";
    const ovName = variantId ? `overview-${variantId}.png` : "overview.png";
    const roomsName = variantId ? `rooms-${variantId}.png` : "rooms.png";

    // Result: Overview (default tab, already active on load). With a boiler,
    // the whole page, so that its card is not cut off.
    const {
      config,
      open_room: openRoom,
      edit_period: editPeriod,
    } = JSON.parse(fs.readFileSync(process.env.SCENARIO_JSON, "utf8"));
    const { boiler: hasBoiler, persons } = config;
    const hasPersons = Object.keys(persons || {}).length > 0;
    if (hasBoiler) await capturePage(out(ovName));
    else await page.screenshot({ path: out(ovName) });
    console.log(`✓ ${ovName}`);

    // Config: the presence & absence periods card, the scenario's edit_period
    // open in its editor.
    if (captureConfig && editPeriod) {
      const card = await page.evaluateHandle((id) => {
        const host = document.querySelector("#mount climate-manager-panel");
        const tab = host.shadowRoot.querySelector(
          "climate-manager-global-settings-tab",
        );
        const found = tab.shadowRoot.querySelector(
          "climate-manager-presence-periods-card",
        );
        found._onEdit(found.config.presence_periods.find((p) => p.id === id));
        return found;
      }, editPeriod);
      await page.waitForTimeout(900);
      await card.screenshot({ path: out("period.png") });
      console.log("✓ period.png");
    }

    // Result: Rooms tab — one expanded room card: the scenario's open_room,
    // else the first one.
    await clickTab("Rooms");
    await expandFirstCard("climate-manager-rooms-tab", openRoom);
    await capturePage(out(roomsName));
    console.log(`✓ ${roomsName}`);

    if (captureConfig) {
      if (hasPersons) {
        // Config: Persons tab — expanded first person card. If the card has an
        // Even / Odd week switcher, capture one screenshot per parity
        // (persons-even.png / persons-odd.png) so both schedules are documented;
        // otherwise capture a single persons.png.
        await clickTab("Persons");
        await expandFirstCard("climate-manager-persons-tab");

        // Detect week-switcher tabs inside the person card's shadow DOM.
        const weekTabs = await page.evaluate(() => {
          const host = document.querySelector("#mount climate-manager-panel");
          const tab = host?.shadowRoot?.querySelector(
            "climate-manager-persons-tab",
          );
          const card = tab?.shadowRoot?.querySelector(
            "climate-manager-person-card",
          );
          const btns = [
            ...(card?.shadowRoot?.querySelectorAll(
              ".week-switcher ha-tab-group-tab",
            ) ?? []),
          ];
          return btns.map((b) => b.textContent.trim()).filter(Boolean);
        });

        // Click a week-switcher tab by its label, inside the person card.
        const clickWeekTab = async (label) => {
          const ok = await page.evaluate((text) => {
            const host = document.querySelector("#mount climate-manager-panel");
            const tab = host?.shadowRoot?.querySelector(
              "climate-manager-persons-tab",
            );
            const card = tab?.shadowRoot?.querySelector(
              "climate-manager-person-card",
            );
            const btns = [
              ...(card?.shadowRoot?.querySelectorAll(
                ".week-switcher ha-tab-group-tab",
              ) ?? []),
            ];
            const btn = btns.find((b) => b.textContent.trim() === text);
            if (!btn) return false;
            btn.click();
            return true;
          }, label);
          if (!ok) throw new Error(`Week tab "${label}" not found`);
          await page.waitForTimeout(500);
        };

        if (weekTabs.length > 0) {
          for (const label of weekTabs) {
            await clickWeekTab(label);
            const file = `persons-${label.toLowerCase()}.png`;
            await capturePage(out(file));
            console.log(`✓ ${file}`);
          }
        } else {
          await capturePage(out("persons.png"));
          console.log("✓ persons.png");
        }
      }

      // Config: zone schedule tabs — one screenshot per zone. The weekly time
      // program is what actually bounds heating: a zone cannot heat before its
      // first scheduled Normal/Comfort period or after the last one, even when
      // an assigned person is present. Enumerate every zone tab (all tab
      // buttons that are not the three fixed tabs or the "+" add button).
      const slugify = (s) =>
        s
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "");

      const zoneLabels = await page.evaluate(() => {
        const host = document.querySelector("#mount climate-manager-panel");
        const btns = [
          ...(host?.shadowRoot?.querySelectorAll(".tab-bar ha-tab-group-tab") ??
            []),
        ];
        const fixed = new Set(["Overview", "Rooms", "Persons", "+"]);
        return btns
          .map((b) => b.textContent.trim())
          .filter((t) => t && !fixed.has(t));
      });
      for (const label of zoneLabels) {
        await clickTab(label);
        const file = `schedule-${slugify(label)}.png`;
        await capturePage(out(file));
        console.log(`✓ ${file}`);
      }
    }
  } else {
    // Standard mode: existing 6-screenshot sequence (unchanged)

    // 1. Overview (default "global" tab)
    await page.screenshot({ path: out("overview.png") });
    console.log("✓ overview.png");

    // 2. Rooms tab
    await clickTab("Rooms");
    await expandFirstCard("climate-manager-rooms-tab");
    await capturePage(out("rooms.png"));
    console.log("✓ rooms.png");

    // 3. Persons tab
    await clickTab("Persons");
    await expandFirstCard("climate-manager-persons-tab");
    await capturePage(out("persons.png"));
    console.log("✓ persons.png");

    // The menu of a presence period, then the window creating a calendar.
    const bar = page.locator(
      "climate-manager-person-card climate-manager-time-bar",
    );
    await bar.locator(".segment").nth(1).click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: out("person-calendars.png") });
    console.log("✓ person-calendars.png");

    await bar.locator(".popup").getByText("New calendar…").click();
    const dialog = page.locator("climate-manager-calendar-dialog");
    await dialog.locator("select").first().selectOption("calendar.alice_sport");
    await page.waitForTimeout(500);
    await page.screenshot({ path: out("calendar-dialog.png") });
    console.log("✓ calendar-dialog.png");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await page.waitForTimeout(500);

    // 4. Default Zone tab (Home)
    await clickTab("Home");
    await capturePage(out("zone.png"));
    console.log("✓ zone.png");

    // 5. Custom zone tab (Upstairs)
    await clickTab("Upstairs");
    await capturePage(out("zone-upstairs.png"));
    console.log("✓ zone-upstairs.png");

    // 6. The whole Overview tab: every global setting, down to the boiler
    // and sensor alignment.
    await clickTab("Overview");
    await capturePage(out("global-settings.png"));
    console.log("✓ global-settings.png");
  }

  // ------------------------------------------------------------------
  await browser.close();
  server.close();
  console.log(`\nDone! Screenshots saved to ${SCREENSHOTS_DIR}`);
}

main().catch((err) => {
  console.error("\nFailed:", err.message);
  server.close();
  process.exit(1);
});
