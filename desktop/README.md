# Nexus desktop app

A small Electron shell that opens the hosted Nexus site in a locked-down window.

- URL: `https://nexuscore-2-0.hilalinventions.workers.dev/` (override with `NEXUS_DESKTOP_URL`).
- Each friend signs in on the hosted login page. Accounts and data stay separate on the backend.
- The shell stores no shared password or token. Node access is off (`nodeIntegration: false`, `sandbox: true`).
- Links to other sites open in the normal browser. In-window navigation stays on the Nexus origin.
- Camera, mic and location permission requests are denied.

## Run from source

```bash
cd desktop
npm install
npm start
```

Check the files without Electron:

```bash
npm run check
```

## Build installers

```bash
npm run dist:win     # Windows NSIS installer
npm run dist:mac     # macOS DMG + zip
npm run dist:linux   # Linux AppImage
```

Output goes to `desktop/release/`. Build each OS on that OS (or in CI). A Mac build needs macOS.

## What Hilal must get to sign and publish

1. **Windows:** a code-signing certificate (OV or EV, `.pfx`/`.p12`) from a CA such as DigiCert, Sectigo or SSL.com. Set `CSC_LINK` to the certificate file path and `CSC_KEY_PASSWORD` to its password before `npm run dist:win`. An EV certificate may need a hardware token or cloud signing service; electron-builder supports Azure Trusted Signing through its config.
2. **macOS:** a paid Apple Developer Program membership. Make a "Developer ID Application" certificate in the Apple Developer portal, export it as `.p12`, and set `CSC_LINK` and `CSC_KEY_PASSWORD`. For notarization set `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD` and `APPLE_TEAM_ID`. Electron-builder notarizes the DMG automatically with these set. Add `entitlements.mac.plist` and `notarize: true` under `build.mac` when the certificate is ready.
3. **Linux:** AppImage needs no signature. Optional GPG signing via `APPIMAGE_SIGNING_KEY`.
4. **Publishing:** create a GitHub fine-grained token with `Contents: write` on `HillaryShehid/NexusCore-2.0`, set `GH_TOKEN`, and run `npx electron-builder --publish always` with a `publish` block (`github`, owner `HillaryShehid`, repo `NexusCore-2.0`). That uploads installers to GitHub Releases for people to download.

Nothing is signed or published yet. This repo only has the shell and build config.
