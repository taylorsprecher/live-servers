# 911 Trans Edu — iOS app

A native iOS shell for the member site at
<https://members.911transedu.net/members/>: a full-screen WKWebView with a
slim native toolbar (back / forward / reload / share), pull-to-refresh, a
loading indicator, and a native error view with Retry. Camera and microphone
capture are auto-granted to the member site itself so the WebRTC member
phone works in-app; links to other hosts open in Safari, and files the site
serves as downloads are handed to the iOS share sheet.

- App name: **911 Trans Edu**
- Bundle ID: **net.911transedu.members**
- iOS 16.0+, Swift 5, SwiftUI + WebKit only (no third-party dependencies)

## How the cloud build works

Taylor has no Mac, so the app is built entirely in GitHub Actions on a
macOS runner. The Xcode project is **generated from `project.yml` by
[XcodeGen](https://github.com/yonaskolb/XcodeGen)** — there is no committed
`.xcodeproj` to keep in sync.

Workflow: **`.github/workflows/build-ios.yml`** (manual dispatch,
*Actions → Build iOS app → Run workflow*).

1. **Default run (`upload` = false):** installs XcodeGen, runs
   `xcodegen generate`, then compiles the app for the iOS Simulator with
   `CODE_SIGNING_ALLOWED=NO`. This proves the code builds — no Apple
   account or secrets needed.
2. **Upload run (`upload` = true):** additionally archives the app with
   automatic signing authenticated by an App Store Connect API key,
   exports the IPA using `ExportOptions.plist`, and uploads it to
   App Store Connect with `xcrun altool`. The workflow fails fast with a
   clear message if any required secret is missing.

## GitHub secrets needed (upload runs only)

| Secret | What it is |
| --- | --- |
| `ASC_KEY_ID` | The App Store Connect API key's Key ID |
| `ASC_ISSUER_ID` | The App Store Connect API key's Issuer ID |
| `ASC_KEY_P8_BASE64` | The key's `.p8` file contents, base64-encoded (`base64 -i AuthKey_XXXXXXXXXX.p8`) |
| `ASC_TEAM_ID` | *(optional)* Apple Developer Team ID — pins the signing team if automatic selection is ambiguous |

## Remaining human steps

1. **Apple Developer Program membership must be active** for the account
   that will publish the app ($99/year, enrolled at
   <https://developer.apple.com/programs/>).
2. **Create the app record in App Store Connect**
   (<https://appstoreconnect.apple.com> → My Apps → +): platform iOS,
   name "911 Trans Edu", bundle ID **net.911transedu.members**, any SKU.
3. **Create an App Store Connect API key** (App Store Connect → Users and
   Access → Integrations → App Store Connect API) with the **App Manager**
   role, download the `.p8` file (it can only be downloaded once), and add
   the three `ASC_*` secrets above to this repo's GitHub secrets.
4. Run the workflow with `upload` = true. The build then appears in App
   Store Connect under the app's TestFlight / App Store version pages,
   ready for metadata, screenshots, and submission for review.

## Layout

- `project.yml` — the XcodeGen project spec (bundle ID, Info.plist values,
  privacy usage strings for camera/microphone, app icon wiring)
- `Sources/` — `App.swift`, `ContentView.swift`, `WebView.swift`
- `Resources/Assets.xcassets` — app icon (single 1024×1024) + accent color;
  the master icon also lives at `Resources/AppIcon-1024.png`
- `ExportOptions.plist` — App Store export settings (automatic signing)
