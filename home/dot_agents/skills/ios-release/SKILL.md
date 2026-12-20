---
name: ios-release
description: Spencer's convention for signing and shipping iOS apps (team H85BMD57JA; swipe-sort, firsttracks, vertmill, pifi and any new one) from CI to TestFlight, and the `ios-signing` CLI that keeps it. Use whenever you add or change an iOS build, TestFlight upload, code signing, certificates, provisioning profiles or App Store Connect secrets in any repo, set up iOS CI for a new app, or Apple emails that a certificate was created, revoked or is expiring.
---

# iOS release

One Apple Developer team (H85BMD57JA, individual) ships every app. Certificates belong to the team, not to a repo or a runner, so every repo signs the same way.

## The convention

- **CI never creates or revokes a certificate.** A GitHub runner is thrown away after each build; a certificate made on it is not. Letting Xcode mint one per run and revoking it afterwards sends Apple's "null null has revoked your certificate" email on every build and eats into the team's certificate limit. That was swipe-sort until December 2026.
- **One CI Apple Development certificate for the whole team.** Its private key lives only in Bitwarden (item `AppStoreConnectAPI`, field `IOS_DEV_CERT_KEY`); repos get it as a `.p12` secret. CI imports it into a temporary keychain before archiving, so Xcode finds a valid identity and makes none.
- **Automatic signing with the App Store Connect API key.** Archive and export run `xcodebuild` with `-allowProvisioningUpdates -authenticationKeyPath/-ID/-IssuerID`, `CODE_SIGN_STYLE=Automatic` and export options `method app-store-connect`, `signingStyle automatic`. Xcode makes or refreshes the profiles for the app and its extensions; the export is signed with Apple's cloud-managed distribution certificate. The key needs the Admin role for cloud signing.
- **No distribution certificate, no stored profiles, no fastlane match.** `ios-signing audit` flags a distribution certificate as a problem.
- **The same five secrets in every repo that uploads:** `ASC_KEY_P8` (the `.p8`, base64), `ASC_KEY_ID`, `ASC_ISSUER_ID`, `IOS_DEV_CERT_P12` (base64) and `IOS_DEV_CERT_PASS`. Set them only with `ios-signing push`; never paste them by hand.
- **Local builds** (a Mac with Xcode signed in to the account, `scripts/testflight.sh`-style) use your own Apple Development certificate and need none of this.

## `ios-signing` (dotfiles, `~/.local/bin`)

It asks for the Bitwarden items through `aac-touchid` (one Touch ID) when the variables are not already set.

```bash
ios-signing audit                                   # list certificates; exit 1 on any deviation or one expiring within 30 days
ios-signing push justmytwospence/<repo> [...]       # set the five secrets from Bitwarden and Apple
ios-signing create                                  # new CI certificate; key stored in Bitwarden first
ios-signing revoke <serial|id> [...]                # irreversible
```

A healthy team has exactly two development certificates: yours (`Apple Development: Spencer Boucher`, made by Xcode on your Mac) and one `Created via API` (the CI one), and no distribution certificate.

## Wiring a repo

Fastlane (swipe-sort, `ios/fastlane/Fastfile`):

```ruby
setup_ci(force: true) # temporary keychain, CI only
import_certificate(certificate_path: p12_path, certificate_password: ENV.fetch("IOS_DEV_CERT_PASS"),
                   keychain_name: "fastlane_tmp_keychain", keychain_password: "")
build_app(..., xcargs: "-allowProvisioningUpdates -authenticationKeyPath … DEVELOPMENT_TEAM=H85BMD57JA",
          export_method: "app-store-connect",
          export_options: { signingStyle: "automatic", teamID: "H85BMD57JA" }, skip_profile_detection: true)
```

Plain `xcodebuild` (firsttracks, `scripts/ios-release.sh`): `security create-keychain` a temporary keychain, `security import` the `.p12` with `-A`, `security set-key-partition-list -S apple-tool:,apple:,codesign:`, put it first in `security list-keychains`, then archive and `-exportArchive` with the API key; delete the keychain on exit.

Then `ios-signing push justmytwospence/<repo>`, run the upload once by hand (`gh workflow run`), and `ios-signing audit`: it must still show one `Created via API` certificate.

## Rotating (yearly; `audit` warns 30 days ahead)

1. `ios-signing create`
2. `ios-signing push` every repo that uploads (`gh secret list -R <repo>` shows `IOS_DEV_CERT_P12`).
3. Run one upload per repo, then `ios-signing revoke <old serial>` and `ios-signing audit`.

Revoking a certificate invalidates every profile that holds it; automatic signing remakes them on the next build.
