# Parallax Eval (mobile)

Flutter client for the Parallax-Eval backend.

## Development run

Default API URL is `http://127.0.0.1:8000/api/v1` (desktop/web with a
local backend). Android emulator: use `http://10.0.2.2:8000/api/v1`
(set it in the app's endpoint dialog or via
`--dart-define=PARALLAX_API_URL=...`). A physical device needs a
reachable HTTPS backend URL; release builds refuse loopback/emulator
URLs.

Android cleartext (plain HTTP) is scoped in **every** build type —
debug, profile and release — by
`android/app/src/main/res/xml/network_security_config.xml`: HTTP is
permitted only to `10.0.2.2`, `127.0.0.1` and `localhost`; every
other host must use HTTPS. A LAN backend over HTTP therefore does
not work out of the box on Android. For local testing only, copy
that file to
`android/app/src/debug/res/xml/network_security_config.xml`, add
your backend's exact LAN address as an extra `<domain>` there, and
delete the copy afterwards — do not commit it.

```bash
flutter pub get
flutter run
flutter test
flutter analyze --no-fatal-infos
```

## Release build

Release artifacts are **never signed with the debug keys**. Supply
one complete signing set — never a mix of the two sources — using a
keystore you create and keep outside this repo:

1. Environment variables (preferred for CI; inject them from the CI
   secret store, never hardcode them in a workflow file):
   `ANDROID_KEYSTORE_PATH`, `ANDROID_KEYSTORE_PASSWORD`,
   `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`.
2. Or copy `android/key.properties.example` to
   `android/key.properties` (gitignored) and fill in `storeFile`,
   `storePassword`, `keyAlias` and `keyPassword` locally. A relative
   `storeFile` is resolved against `mobile/android/`; an absolute
   path outside the repo is preferred. Use forward slashes in
   Windows paths (properties parsing treats `\` as an escape).

Never commit a keystore (`*.keystore`/`*.jks`), a filled
`key.properties`, or any signing password. With no signing set, an
incomplete set, or a missing keystore file, release packaging
(`flutter build apk/appbundle --release`, and likewise
`flutter run --release`) fails with an error naming what is
missing; debug/profile builds are unaffected.

The API base URL is supplied at build time; no secret is embedded by default:

```bash
flutter build apk --release --dart-define=PARALLAX_API_URL=https://your-api.example.com/api/v1
```

For a trusted/private deployment only, an API key can also be supplied with
`--dart-define=PARALLAX_API_KEY=...`. A key embedded in a distributed mobile
app is extractable and is **not** a public-client secret; do not ship a
production key in a public build.

## Public demo (web, mixed real & mock)

The portfolio demo build mixes precomputed real labels, a capped real
mini-run, and mock flows, each labelled REAL or MOCK in-app:

```bash
flutter build web --release \
  --dart-define=PARALLAX_PUBLIC_DEMO=true \
  --dart-define=PARALLAX_API_URL=/api/v1
```

`/api/v1` resolves same-origin (the backend serves the build via
`DEMO_STATIC_DIR`); no `PARALLAX_API_KEY` is passed or sent, and
delete/export/custom-endpoint actions are hidden and guarded.
See `docs/DEPLOYMENT.md` §12 for the Render/Vercel deploy steps.
