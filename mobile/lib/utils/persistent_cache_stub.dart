/// Non-web fallback: in-memory only (per session, not across
/// restarts). Same API as the web implementation so callers do not
/// branch on platform.
final Map<String, String> _memory = <String, String>{};

/// Whether values survive a refresh/restart on this platform.
bool get persistentCacheIsPersistent => false;

String? persistentCacheRead(String key) => _memory[key];

void persistentCacheWrite(String key, String value) {
  _memory[key] = value;
}

void persistentCacheRemove(String key) {
  _memory.remove(key);
}
