# MyoTFT

Local Windows TFT companion and automatic reference overlay built with Tauri 2, React, Vite and TypeScript.

**Current decisions and recovery map: [CURRENT_STATE.md](CURRENT_STATE.md). Read it before changing behavior.**

## Run the current desktop release

`D:/Project/MetaTFT/MyoTFT-overlay.exe` is the canonical executable. The project `desktop-dist` folder mirrors that release and includes a release manifest/checksum. Current builds show an `auto-data-...` identity in the app. Publish both paths through `scripts/Publish-Desktop.ps1`, which rejects the retired credential flow and records source/bundle hashes.

Open the app: **Tier List loads automatically from the server, without entering any connection code, token or key.** The VPS serves only aggregate JSON and the collector; no web UI is deployed there.

## Implemented features

- Anonymous automatic aggregate data, refresh/retry, cached last successful in-memory snapshot.
- Meta v2 using Avg Place, Top4, Win, stability and Pick Rate, conservative sample shrinkage and S/A/B/C/D tiers. Eligible exact-board publisher ratings add transparent consensus scores; original VN metrics remain intact. Durable history and SQL examples: service/META_CONSENSUS.md. A separate six-hour VPS timer refreshes publisher data.
- Exact final-board grouping by set/patch/queue; sample thresholds and unknown-patch warnings.
- Bundled Vietnamese Data Dragon art, observed stars and equipment, static Unlock corner markers and conditions.
- Up to two pinned reference directions, including stars/equipment, in a separate frameless Tauri overlay.
- Opt-in held-F8 roll/buy assistance under Overlay settings: explicit F6 calibration, local Windows OCR, per-target additional-copy quotas, gold floor and per-arming spend/roll limits. Starts disarmed/scan-only; Escape disarms. Native implementation/limitations: [service/SEMI_AUTO_NATIVE.md](service/SEMI_AUTO_NATIVE.md).
- Automatic TFT Unreal lifecycle/foreground detection; preview and manual hide controls.
- No fictional catalog, favorites or snapshot-import modules remain.
- Public Set19 reference guides are crawled from TFTAcademy/TFTactics by `uv run --no-project --offline python -m service.meta_source`. The VPS refresh timer runs daily at approximately 03:30 with a bounded randomized delay. This performs bounded public HTTPS downloads and atomically replaces `src/data/meta-guides.json`; rebuild the desktop to ship the pinned snapshot. No publisher JavaScript is executed. Non-public guides, ambiguous name mappings and cross-variant board joins are excluded. Guides carry source/date attribution; early/mid positions are absent when no verified source supplies them. Trait badges count only reached base-champion thresholds, without emblem/augment modifiers.

## Composition details

Rows expand into attributed authored guides, observed equipment alternatives and comp-family optional variants. User-authored hex placement and cost-based planning controls were removed; source positions/stages are shown only when a crawler source provides them. Augment recommendations are presented inside the overlay as three compact banners after you choose the current augment; each shows the composition tier, source score, composition and pin action. The augment's own tier is shown only when a source provides it. Reference portraits have target badges. This does not detect augment choices or mark live shop cards. Component recipes remain unavailable. Augment suggestions are editorial, not calibrated winrates or a live-board fit estimate.

## Scope and limits

Example stars/items are observed configurations, not a claim of optimal builds. Unlock metadata does not read the current player's quest state. Unknown patches remain provisional. The user explicitly authorized held-key shop OCR and ordinary Windows mouse input; this supersedes the earlier no-input scope. There is no board recognition, opponent scouting, combat prediction, selling, memory access, injection, anti-cheat bypass or unattended play. Live purchase/roll/focus acceptance is still pending; OS OCR fixtures and native policy tests do not establish game compatibility or Riot approval.

## Development and verification

`npm.cmd run test -- --run`, `npm.cmd run lint`, `npm.cmd run build`.

Python service: `uv run --no-project --offline python -m unittest discover -s service/tests -q`.

Desktop: `npm.cmd run tauri build -- --debug --no-bundle`; Rust checks use the manifest in `src-tauri/Cargo.toml`. API integration tests are opt-in through `MYOTFT_LIVE_ACCEPTANCE=1` and require no token.

## Documentation

- [Current contract](CURRENT_STATE.md)
- [Roadmap](PLAN.md)
- [Overlay research](OVERLAY_RESEARCH.md)
- [Meta scoring/API](service/META_V2.md)
- [Stars, equipment and Unlock](service/BUILDS_AND_UNLOCKS.md)
- [Riot readiness and policy history](RIOT_API_READINESS.md)
- [Knowledge graph](graphify-out/GRAPH_REPORT.md)

Earlier README/plan content is preserved under `docs/history` and records superseded states, including the removed connection-token flow. It must not be used to reintroduce that behavior.
