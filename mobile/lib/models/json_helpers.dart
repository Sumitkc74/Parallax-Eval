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

List<dynamic> jsonList(dynamic value) => value is List ? value : const [];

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

/// Parses an API/asset timestamp as UTC.
///
/// The backend emits UTC timestamps, but some arrive naive (no
/// offset, e.g. `2026-12-17T04:47:05`). [DateTime.tryParse] reads
/// a naive value as browser/device-local time, so converting it
/// to UTC for display would shift the label by the local offset.
/// Appending `Z` when no offset is present pins a naive value to
/// the UTC instant the backend meant. A value that already
/// carries `Z` or a numeric offset is parsed unchanged (the same
/// instant, normalised to UTC). Null/blank/unparseable -> null.
DateTime? parseApiTimestampUtc(String? value) {
  final text = value?.trim() ?? '';
  if (text.isEmpty) return null;
  // The offset check needs a time part: a date-only value's
  // trailing `-17` (the day) is not a numeric offset.
  final hasTime = text.contains('T') || text.contains(' ');
  final hasZone = text.endsWith('Z') ||
      text.endsWith('z') ||
      (hasTime && RegExp(r'[+-]\d{2}(:?\d{2})?$').hasMatch(text));
  final String candidate;
  if (hasZone) {
    candidate = text;
  } else if (hasTime) {
    candidate = '${text}Z';
  } else {
    // Date-only: midnight UTC, not local midnight.
    candidate = '${text}T00:00:00Z';
  }
  return DateTime.tryParse(candidate)?.toUtc();
}
