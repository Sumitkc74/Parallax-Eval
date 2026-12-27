/// Small key/value cache that survives a page refresh on web.
///
/// On web this is backed by `window.localStorage` (see
/// `persistent_cache_web.dart`), so a cached value is readable
/// synchronously on the next load, before any network or asset
/// fetch. Off web there is no storage package in this app, so the
/// stub keeps values in memory for the session only — callers must
/// treat a miss as normal and fall back to their source of truth.
/// No new dependency is needed either way; the conditional import
/// keeps `dart:js_interop` out of non-web builds.
export 'persistent_cache_stub.dart'
    if (dart.library.js_interop) 'persistent_cache_web.dart';
