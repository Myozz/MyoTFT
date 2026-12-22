# MyoTFT

MyoTFT is a Windows TFT companion and overlay built with **Tauri 2, React, Vite, TypeScript and Rust**.

It provides:

- Anonymous meta Tier List data from the MyoTFT aggregate API.
- Comp-family grouping with optional champion variants.
- Source-backed composition guides, augments, traits, stars and observed items.
- Champion statistics and observed top-three item combinations.
- TFT lifecycle detection and pinned overlay references.
- Optional, user-armed shop OCR and held-key roll/buy assistance.
- Riot TFT match collection and aggregate processing in `service/`.

## Project layout

- `src/` — desktop UI and overlay.
- `src-tauri/` — native Windows overlay, lifecycle detection and OCR assistance.
- `service/` — collector, Riot transport, aggregation, metadata crawling and snapshot refresh.
- `public/tft/` and `src/data/` — bundled TFT assets and reference metadata.
- `.github/` — collector workflow examples.

## Run the desktop app

```powershell
npm install
npm run dev
```

Build the Tauri desktop app:

```powershell
npm run tauri build -- --debug --no-bundle
```

The production release is published to `D:\Project\MetaTFT\MyoTFT-overlay.exe` by `scripts/Publish-Desktop.ps1`.

## Refresh public reference data

```powershell
uv run --no-project --offline python -m service.meta_source
```

The crawler uses bounded public requests and requires no key. Configure private Riot collection through environment variables based on `service/.env.example`; never commit credentials.

## Verify changes

```powershell
npm.cmd run test -- --run
npm.cmd run lint
npm.cmd run typecheck
uv run --no-project --offline python -m unittest discover -s service/tests -q
cargo test --manifest-path src-tauri/Cargo.toml
```

The desktop client does not contain a Riot API key or connection-code prompt. The VPS provides aggregate data and collector services; it does not host the desktop UI.
