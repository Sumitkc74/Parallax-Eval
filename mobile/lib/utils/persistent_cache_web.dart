// @dart = 3.3
import 'dart:js_interop';

@JS('window')
external _Window get _window;

extension type _Window._(JSObject _) implements JSObject {
  external _Storage get localStorage;
}

extension type _Storage._(JSObject _) implements JSObject {
  external String? getItem(String key);
  external void setItem(String key, String value);
  external void removeItem(String key);
}

/// In-memory mirror used when localStorage is unavailable or
/// throws (private mode, quota, disabled storage): the session
/// still gets cache hits, just not across refreshes.
final Map<String, String> _memory = <String, String>{};

/// Whether values survive a refresh/restart on this platform.
bool get persistentCacheIsPersistent => true;

String? persistentCacheRead(String key) {
  try {
    final value = _window.localStorage.getItem(key);
    if (value != null) {
      _memory[key] = value;
      return value;
    }
  } catch (_) {
    // Fall through to the in-memory mirror.
  }
  return _memory[key];
}

void persistentCacheWrite(String key, String value) {
  _memory[key] = value;
  try {
    _window.localStorage.setItem(key, value);
  } catch (_) {
    // Storage full/blocked: keep the in-memory copy only.
  }
}

void persistentCacheRemove(String key) {
  _memory.remove(key);
  try {
    _window.localStorage.removeItem(key);
  } catch (_) {
    // Nothing else to clean up.
  }
}
