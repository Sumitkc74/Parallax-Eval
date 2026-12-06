/// Type-safe JSON field extraction for API payloads.
///
/// The backend is typed, but a proxy error page, a schema drift, or a
/// legacy record must not crash parsing with a cast error (e.g. a
/// `config` value that is a string, a count encoded as a double, or a
/// nested map with non-string keys). Wrong-typed values degrade to
/// null / 0 / empty instead of throwing.
String? jsonString(dynamic value) {
  if (value is String) return value;
  if (value is num || value is bool) return value.toString();
  return null;
}

int jsonInt(dynamic value) {
  if (value is num) return value.isFinite ? value.toInt() : 0;
  if (value is String) return int.tryParse(value.trim()) ?? 0;
  return 0;
}

double? jsonDouble(dynamic value) {
  // NaN/Infinity (numeric or string-encoded) are not measurements.
  if (value is num) {
    final d = value.toDouble();
    return d.isFinite ? d : null;
  }
  if (value is String) {
    final d = double.tryParse(value.trim());
    return (d != null && d.isFinite) ? d : null;
  }
  return null;
}

bool jsonBool(dynamic value) => value == true;

Map<String, dynamic>? jsonMap(dynamic value) {
  if (value is Map) {
    return value.map((k, v) => MapEntry(k.toString(), v));
  }
  return null;
}

List<dynamic> jsonList(dynamic value) =>
    value is List ? value : const [];

/// Strict string: wrong-typed values (numbers/bools/maps) are unknown,
/// not stringified into a plausible-looking value.
String? jsonStringStrict(dynamic value) => value is String ? value : null;

bool? jsonBoolOrNull(dynamic value) => value is bool ? value : null;

/// Only the map entries of a list payload; non-map entries are dropped
/// instead of crashing item builders that index into them.
List<Map<String, dynamic>> jsonMapList(dynamic value) => [
      for (final item in jsonList(value))
        if (jsonMap(item) != null) jsonMap(item)!,
    ];
