#!/usr/bin/env bash
# Optional split hosting: Flutter web demo on Vercel, mock API on
# Render (or similar). Set PARALLAX_API_URL in Vercel to the deployed
# demo API, e.g. https://parallax-eval-demo.onrender.com/api/v1, and
# set that API's CORS_ORIGINS to the exact Vercel origin. No API key
# is used or embedded.
set -euo pipefail

: "${PARALLAX_API_URL:?Set PARALLAX_API_URL to the deployed demo API URL (https://.../api/v1)}"
case "$PARALLAX_API_URL" in
  https://*/api/v1) ;;
  *) echo "PARALLAX_API_URL must be https://<host>/api/v1" >&2; exit 1 ;;
esac

# Pinned to the CI Flutter version (.github/workflows/ci.yml), like
# Dockerfile.demo: floating `stable` drift broke CI before and
# pubspec.lock requires Flutter >=3.44 / Dart >=3.12. Bump together.
if [ ! -x flutter/bin/flutter ]; then
  git clone --depth 1 -b 3.50.1 https://github.com/flutter/flutter.git flutter
fi
export PATH="$PWD/flutter/bin:$PATH"
flutter config --enable-web
cd mobile
flutter pub get
flutter build web --release \
  --dart-define=PARALLAX_PUBLIC_DEMO=true \
  --dart-define="PARALLAX_API_URL=$PARALLAX_API_URL"
