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
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value.trim()) ?? 0;
  return 0;
}

double? jsonDouble(dynamic value) {
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value.trim());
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
